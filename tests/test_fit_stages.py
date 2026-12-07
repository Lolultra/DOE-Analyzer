"""Fit stages in doea_core: what to fit, recording a fit from the report,
rule checks and cards, refits after accepted changes, report notes, JMP
steps, optimum and confirmation. JMP is replaced by the synthetic report."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fixture_tools as FT  # noqa: E402
import doea_core as core  # noqa: E402
import doea_jsl as J  # noqa: E402


def jsl_ok(x):
    if isinstance(x, bool) or x is None or isinstance(x, float):
        return False
    if isinstance(x, (str, int)):
        return True
    if isinstance(x, list):
        return all(jsl_ok(i) for i in x)
    if isinstance(x, dict):
        return all(isinstance(k, str) and jsl_ok(i) for k, i in x.items())
    return False


script = "\n".join(l for l in FT.read("synthetic_custom_design.jsl").split("\n") if not l.startswith("//"))
ext = FT.read("synthetic_fit_report.json")
st = core.load_table(core.new_state(), json.dumps(FT.describe(script)))["state_json"]
st = core.set_consent(st, 1, 0, 0, "Claude", "now")
core.AVAILABLE = set(core.STAGES)          # the JSL wiring follows; here every stage may run
for _ in range(2):                         # context -> check -> fit
    st = core.advance(st)["state_json"]
assert json.loads(st)["stage"] == "fit"

# 1) the first fit: both responses share the planned model -> one launch
plan = core.fit_plan(st)
assert plan["n"] == 1 and plan["scripts"][0]["responses"] == ["Yield", "Impurity"] and plan["verified"] == 0
fm = J.parse_one(plan["scripts"][0]["script"])
assert fm["name"] == "Fit Model" and J.arg(fm, "Run") is not None and len(J.arg(fm, "Effects")["args"]) == 8
rf = core.record_fit(st, '["Yield", "Impurity"]', ext, json.dumps({"Yield": [0.2, -1.1, 3.4] + [0.1] * 15}))
assert rf["ok"] == 1 and rf["fit_ids"] == ["F1", "F2"] and rf["notes"] == [], rf
st = rf["state_json"]
s = json.loads(st)
assert s["fit_count"] == 2 and all(m["needs_fit"] == 0 for m in s["models"].values())
assert s["proposals"] == [] and core.fit_plan(st)["n"] == 0          # no cards before the reduce stage
assert any(c["code"] == "outlier" and c["rows"] == [3] for c in s["fit_checks"])
assert s["decisions"][-1].startswith("Fit F1, F2: Yield with 8 terms")
notes = core.report_notes(st, "Yield")
assert notes[0].startswith("Summary of Fit: RSquare 0.962") and any("Lack Of Fit: p = 0.6656" in n for n in notes)
assert any(n.startswith("Active at p <= 0.05: Temperature, Time, Supplier") for n in notes)
assert any("Check rows 3" in n for n in notes) and core.report_notes(st, "Nope") == []
assert core.stage_start(st).startswith("The first fit is done")
assert any("Model script" in x for x in core.jmp_steps(st))
v = core.view(st)
assert jsl_ok(v) and v["jmp_steps"] and v["confidence"] == "medium"
assert core.record_fit(st, '["Nope"]', ext)["ok"] == 0 and core.record_fit(st, '["Yield"]', "{}")["ok"] == 0
pl = core.build_payload(st)
assert [f["id"] for f in pl["fits"]] == ["F1", "F2"] and any("studentized" in c["text"] for c in pl["fit_checks"])
print("first fit ok")

# 2) reduce: cards, accept -> refit only that response, then new cards
st = core.advance(core.advance(st)["state_json"])["state_json"]      # diagnose -> reduce
s = json.loads(st)
assert s["stage"] == "reduce" and {p["response"] for p in s["proposals"]} == {"Yield", "Impurity"}
py = next(p for p in s["proposals"] if p["response"] == "Yield")
ap = core.apply_proposal(st, py["id"], "accept")
st = ap["state_json"]
plan = core.fit_plan(st)
assert plan["n"] == 1 and plan["scripts"][0]["responses"] == ["Yield"]
assert "Temperature * :Catalyst" not in plan["scripts"][0]["script"] and ", Run )" in plan["scripts"][0]["script"]
rf2 = core.record_fit(st, '["Yield"]', ext)
assert rf2["ok"] == 1 and rf2["fit_ids"] == ["F3"]
assert any("not matched" in n and "Temperature*Catalyst" in n for n in rf2["notes"]), rf2["notes"]
s = json.loads(rf2["state_json"])
assert [f["id"] for f in core._latest_facts(s)] == ["F3", "F2"] or [f["id"] for f in core._latest_facts(s)] == ["F2", "F3"]
ids = {p["id"] for p in s["proposals"]}
assert py["id"] not in ids and len(ids) == len(set(ids))                # fresh ids, no reuse
st = rf2["state_json"]
# moving on with open cards is logged and clears them
st = core.advance(st)["state_json"]
s = json.loads(st)
assert s["stage"] == "interpret" and s["proposals"] == [] and "open proposal" in s["decisions"][-1]
print("reduce and refit ok")

# 3) optimum and confirmation
st = core.advance(st)["state_json"]
ro = core.record_optimum(st, json.dumps({"settings": {"Temperature": 90, "Time": 6, "Catalyst": 1.0, "Supplier": "A"},
                                         "predictions": {"Yield": {"value": 88, "lower": 84, "upper": 92}},
                                         "desirability": 0.81}))
st = ro["state_json"]
assert ro["n_findings"] == 1 and json.loads(st)["optimum_checks"][0]["code"] == "optimum_on_edge"
pl = core.build_payload(st)
assert pl["optimum"]["settings"]["Temperature"] == 90 and pl["optimum_checks"][0]["text"].startswith("The best setting")
assert core.next_steps(st)[0]["code"] == "shift_range"
assert any(c.startswith("The best setting") for c in core.view(st)["check_texts"])
rc = core.record_confirmation(st, json.dumps({"Yield": [86, 89, 87.5]}))
assert rc["ok"] == 1 and "confirmed" in rc["results"][0]
assert json.loads(rc["state_json"])["decisions"][-1].startswith("Confirmation: Yield")
assert core.build_payload(rc["state_json"])["confirmation"][0].startswith("Yield")
assert jsl_ok(core.view(rc["state_json"]))
md = core.summary_markdown(rc["state_json"])
assert "Confirmation" in md and "Fit F3" in md and "## Fits (computed by JMP)" in md
assert "## Best settings" in md and "Temperature = 90" in md and "## Next experiment" in md
print("optimum and confirmation ok")
print("ALL OK")
