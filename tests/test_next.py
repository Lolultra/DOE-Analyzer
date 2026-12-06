"""Rules for the last stages (optimum, confirmation, next experiment) and the
hand-off to DOE Interviewer."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fixture_tools as FT  # noqa: E402
import doea_design as D  # noqa: E402
import doea_facts as F  # noqa: E402
import doea_model as M  # noqa: E402
import doea_next as N  # noqa: E402
import doea_core as core  # noqa: E402

script = "\n".join(l for l in FT.read("synthetic_custom_design.jsl").split("\n") if not l.startswith("//"))
info = FT.describe(script)
des = D.read_design(json.dumps(info))["design"]
models = M.initial_models(des)
facts = F.build_facts(json.loads(FT.read("synthetic_fit_report.json")), 1, {r: m["terms"] for r, m in models.items()}, des)

# 1) optimum checks
opt = {"settings": {"Temperature": 89.9, "Time": 5, "Catalyst": 1.2, "Supplier": "A"},
       "predictions": {"Yield": {"value": 88, "lower": 60, "upper": 116}, "Impurity": {"value": 0.5, "lower": 0.2, "upper": 1.7}},
       "desirability": 0.42}
oc = {c["code"]: c for c in N.optimum_checks(opt, des)}
assert oc["optimum_on_edge"]["text"].startswith("The best setting of Temperature is at the high end"), oc
assert "low_desirability" in oc and "wide_interval" in oc and oc["may_miss_limit"]["response"] in ("Yield", "Impurity")
assert N.optimum_checks({"settings": {"Temperature": 95}}, des)[0]["code"] == "optimum_outside"
assert N.optimum_checks({"settings": {"Temperature": 75}, "desirability": 0.9}, des) == []
print("optimum checks ok")

# 2) confirmation runs
plan = N.confirmation_plan(opt, 3)
assert plan["n_runs"] == 3 and plan["expect"]["Yield"]["lower"] == 60 and "3 times" in plan["text"]
cc = {x["response"]: x for x in N.check_confirmation({"Yield": [85, 87, 90], "Impurity": [2.0, 2.1, "."]}, plan["expect"])}
assert cc["Yield"]["inside"] == 1 and "confirmed" in cc["Yield"]["text"]
assert cc["Impurity"]["inside"] == 0 and cc["Impurity"]["n"] == 2 and "does not hold" in cc["Impurity"]["text"]
mixed = N.check_confirmation({"Yield": [55, 90, 92]}, plan["expect"])[0]
assert mixed["inside"] == 0 and "fall outside" in mixed["text"]
print("confirmation ok")

# 3) next experiment
lof = [{"code": "lack_of_fit", "level": "warning", "text": ""}]
no_quad = [dict(f, terms=[t for t in f["terms"] if t["kind"] != "quadratic"]) for f in facts]
recs = N.next_experiment(des, no_quad, lof, (), False)
assert recs[0]["code"] == "augment_rsm" and "Augment Design" in recs[0]["how"]
recs = N.next_experiment(des, facts, lof, (), False)          # quadratic term already in the model
assert "augment_rsm" not in [r["code"] for r in recs]
recs = N.next_experiment(des, facts, [], [{"code": "optimum_on_edge"}], False)
assert recs[0]["code"] == "shift_range"
scr = dict(des, design_type="Definitive Screening Design")
recs = N.next_experiment(scr, facts, [], (), False)
ra = next(r for r in recs if r["code"] == "refine_active")
# every main effect is active for at least one response, so none is dropped
assert "(none)" in ra["how"] and "Temperature" in ra["why"], ra
one = [dict(facts[0], terms=[dict(t, p=0.5) if t["term"] in ("Catalyst", "Time*Catalyst", "Temperature*Catalyst") else t
                             for t in facts[0]["terms"]])]
ra1 = next(r for r in N.next_experiment(scr, one, [], (), False) if r["code"] == "refine_active")
assert "(Catalyst)" in ra1["how"], ra1
recs = N.next_experiment(des, facts, [{"code": "no_pure_error"}], (), True)
assert [r["code"] for r in recs] == ["replicate", "bayes_opt"], recs
assert N.next_experiment(des, facts, [], (), False)[0]["code"] == "confirm_and_document"
print("next experiment ok")

# 4) hand-off to DOE Interviewer
st = json.loads(core.load_table(core.new_state(), json.dumps(info))["state_json"])
st["facts"] = facts
st["context"]["run_notes"] = ["Run 5 was lost: the reactor leaked."]
sess = core.export_interviewer_session(json.dumps(st))
d = json.loads(sess)
assert d["app"] == "DOE Interviewer" and d["state"]["phase"] == "review"
s = d["state"]
assert [f["name"] for f in s["factors"]] == ["Temperature", "Time", "Catalyst", "Supplier"]
assert s["factors"][3]["type"] == "Categorical" and s["factors"][3]["levels"] == ["A", "B"]
assert s["responses"][0]["noise_sd"] == 1.21 and s["responses"][0]["lower_limit"] == 70
ee = s["constraints"]["expected_effects"]
assert any("curvature in Temperature*Temperature" in x for x in ee)
assert any("higher Temperature raises Yield" in x for x in ee), ee
assert any("Run 5 was lost" in x for x in s["prior_knowledge"])
assert any(x.startswith("Recommended next step") for x in s["prior_knowledge"])
assert all(ord(ch) < 128 for ch in sess)
assert core.export_interviewer_session(core.new_state()) == ""
# DOE Interviewer's own reader accepts the file (only where its checkout is next to this one)
iv_py = os.path.join(os.path.dirname(os.path.dirname(HERE)), "doe-interviewer", "src", "py")
if os.path.isdir(iv_py):
    sys.path.insert(0, iv_py)
    import doei_core
    r = doei_core.read_session(sess)
    assert r["ok"] == 1, r
    v = doei_core.view(r["state_json"])
    assert v["n_factors"] == 4 and v["n_responses"] == 2, v
    print("read by DOE Interviewer ok")
print("hand-off ok")
print("ALL OK")
