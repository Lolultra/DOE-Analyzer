"""Analysis core: JSL reader, design, data checks, facts, reduction, grounding,
payload and consent, reply processing. Fixtures: tests/fixtures (recorded ones
from DOE Interviewer; synthetic ones are marked as such in their first lines)."""
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fixture_tools as FT  # noqa: E402
import doea_jsl as J  # noqa: E402
import doea_design as D  # noqa: E402
import doea_checks as C  # noqa: E402
import doea_facts as F  # noqa: E402
import doea_model as M  # noqa: E402
import doea_grounding as G  # noqa: E402
import doea_core as core  # noqa: E402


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


def strip_comments(text):
    return "\n".join(l for l in text.split("\n") if not l.startswith("//"))


# ---------------------------------------------------------------------------
# 1) the JSL reader on scripts JMP 19 really wrote (recorded fixtures)
# ---------------------------------------------------------------------------
dialogs = J.parse(FT.read("jmp19_doe_dialogs.jsl"))
doe_calls = [n for n in dialogs if n.get("t") == "call" and n["name"] == "DOE"]
assert len(doe_calls) >= 8, len(doe_calls)
kinds = {c["args"][0]["name"] for c in doe_calls}
assert {"Screening Design", "Response Surface Design"} <= kinds, kinds
for c in doe_calls:
    assert D.design_type({"DOE Dialog": c["src"]}, {}) in D.DESIGN_TYPES.values(), c["args"][0]["name"]
suz = J.parse_one(FT.read("interviewer_suzuki_factors.jsl"))
assert suz["name"] == "New Table" and J.value(suz["args"][0]).startswith("Optimization - Suzuki")
info_suz = FT.describe(FT.read("interviewer_suzuki_factors.jsl"))
assert info_suz["table_vars"]["Run budget"] == 24 and len(info_suz["columns"]) == 4
r = D.read_design(json.dumps(info_suz))
assert r["ok"] == 0 and "No responses" in r["error"] and len(r["design"]["factors"]) == 4
assert r["design"]["factors"][3]["changes"] == "Hard" and r["design"]["factors"][0]["units"] == "C"
assert r["design"]["factors"][1]["low"] == 0.5 and r["design"]["factors"][1]["high"] == 2
# odd names, strings with escapes, nesting, missing values
n = J.parse_one('Fit Model( Y( :Name( "Yield %" ) ), Effects( :"a b"n, :B[:A], :X * :X & RS ), Set Values( [1, ., -2] ), '
                'Note( "say \\!"hi\\!"" ) )')
assert J.value(J.arg(n, "Set Values")["args"][0]) == [1, None, -2]
assert J.value(J.arg(n, "Note")["args"][0]) == 'say "hi"'
print("jsl reader ok")

# ---------------------------------------------------------------------------
# 2) design tables
# ---------------------------------------------------------------------------
custom_script = strip_comments(FT.read("synthetic_custom_design.jsl"))
info = FT.describe(custom_script)
r = D.read_design(json.dumps(info))
assert r["ok"] == 1, r["error"]
des, data = r["design"], r["data"]
assert des["design_type"] == "Custom Design" and des["n_rows"] == 18
assert [f["name"] for f in des["factors"]] == ["Temperature", "Time", "Catalyst", "Supplier"]
sup = des["factors"][3]
assert sup["role"] == "Categorical" and sorted(sup["levels"]) == ["A", "B"]
temp = des["factors"][0]
assert temp["low"] == 60 and temp["high"] == 90 and temp["units"] == "C" and temp["coding"] == [60.0, 90.0]
y = des["responses"][0]
assert y["name"] == "Yield" and y["goal"] == "Maximize" and y["lower"] == 70 and y["upper"] == 95
assert des["model"]["ok"] == 1 and des["model"]["y"] == ["Yield", "Impurity"]
labels = [t["label"] for t in des["model"]["terms"]]
assert labels == ["Temperature", "Time", "Catalyst", "Supplier", "Temperature*Time", "Temperature*Catalyst",
                  "Time*Catalyst", "Temperature*Temperature"], labels
assert des["model"]["terms"][0]["attrs"] == ["RS"]
assert set(des["script_names"]) == {"Model", "DOE Dialog"}
assert data["Yield"][4] is None and len(data["Temperature"]) == 18
assert D.parameter_count(des["model"]["terms"], des) == 9
assert "Custom Design: 18 runs, 4 factors" in D.design_summary(des)
pub = D.public_design(des)
assert "scripts" not in pub and "data" not in json.dumps(pub) and pub["planned_model"]["terms"] == labels
assert all("values" not in json.dumps(f) for f in pub["factors"])
# the Model script read from Get Property alone (no table script)
info2 = dict(info)
info2.pop("table_script")
r2 = D.read_design(json.dumps(info2))
assert r2["ok"] == 1 and r2["design"]["model"]["ok"] == 1 and r2["design"]["design_type"] == ""
info3 = dict(info, excluded_rows=[[3], [7.0], [3]])          # As List( column matrix ) from JSL
assert D.read_design(json.dumps(info3))["design"]["excluded_rows"] == [3, 7]

split = FT.describe(strip_comments(FT.read("synthetic_split_plot.jsl")))
rs = D.read_design(json.dumps(split))
assert rs["ok"] == 1, rs["error"]
ds = rs["design"]
assert ds["whole_plot"] == "Whole Plots" and "Whole Plots" not in [f["name"] for f in ds["factors"]]
assert ds["factors"][0]["name"] == "Oven Temp" and ds["factors"][0]["changes"] == "Hard"
assert any(D.is_random(t) for t in ds["model"]["terms"])
mix = FT.describe(strip_comments(FT.read("synthetic_mixture.jsl")))
rm = D.read_design(json.dumps(mix))
assert rm["ok"] == 1 and rm["design"]["design_type"] == "Mixture Design"
dm = rm["design"]
assert dm["model"]["no_intercept"] == 1 and all(f["role"] == "Mixture" for f in dm["factors"])
assert D.parameter_count(dm["model"]["terms"], dm) == 6          # no intercept in a mixture model
# a model script with an effect the add-in cannot read is never rewritten
# response added by hand (no Response Limits, no Model script): numeric columns without a role
info_nr = json.loads(json.dumps(info))
info_nr.pop("table_script")
info_nr.pop("model_script")
for c in info_nr["columns"]:
    c["response_limits"] = ""
    c["script"] = ""
rn = D.read_design(json.dumps(info_nr))
assert rn["ok"] == 1 and [r["name"] for r in rn["design"]["responses"]] == ["Yield", "Impurity"], rn["error"]
assert any("taken as responses" in n for n in rn["design"]["notes"]) and rn["design"]["model"]["ok"] == 0
bad = D.parse_fit_model('Fit Model( Y( :Y ), Effects( :A, Polynomial( :B, 3 ) ) )')
assert bad["ok"] == 0 and "cannot read" in bad["error"]
assert D.parse_fit_model("")["ok"] == 0
print("design tables ok")

# ---------------------------------------------------------------------------
# 3) scripts the add-in writes
# ---------------------------------------------------------------------------
s = D.fit_model_script(des["model"], des["model"]["terms"][:3], ["Yield"])
assert s == ('Fit Model( Y( :Yield ), Effects( :Temperature & RS, :Time & RS, :Catalyst & RS ), '
             'Personality( "Standard Least Squares" ), Emphasis( "Effect Screening" ), Run )'), s
J.parse_one(s)                                             # stays valid JSL for the reader
s2 = D.fit_model_script(ds["model"], ds["model"]["terms"])
assert ":Whole Plots & Random" in s2 and 'Method( "REML" )' in s2 and ":Oven Temp * :Coating" in s2
s3 = D.fit_model_script(dm["model"], dm["model"]["terms"])
assert "No Intercept( 1 )" in s3 and ":Resin & Mixture" in s3
assert J.col_text("Yield %") == ':Name( "Yield %" )' and J.col_text("Oven Temp") == ":Oven Temp"
hc = D.hidden_copy_script(custom_script.strip(), "Copy of it")
assert hc.startswith('New Table( "Copy of it", Invisible,') and J.parse_one(hc)["name"] == "New Table"
assert D.hidden_copy_script("Open( \"x.jmp\" )", "c") == ""
print("scripts ok")

# ---------------------------------------------------------------------------
# 4) data checks
# ---------------------------------------------------------------------------
dc = C.data_checks(des, data)
codes = [c["code"] for c in dc["checks"]]
assert "response_missing" in codes and "run_order" in codes and "centre_points" in codes, codes
miss = next(c for c in dc["checks"] if c["code"] == "response_missing")
assert miss["rows"] == [5] and miss["response"] == "Yield" and "Yield" in miss["text"]
assert dc["stats"]["n_centre"] == 4 and dc["stats"]["n_parameters"] == 9
assert dc["stats"]["responses"]["Impurity"]["pure_error_df"] == 2
assert dc["stats"]["responses"]["Impurity"]["error_df"] == 9
assert not any(c["level"] == "error" for c in dc["checks"]), [c["text"] for c in dc["checks"] if c["level"] == "error"]
for c in dc["checks"]:                       # findings never carry measured values
    for v in data["Yield"]:
        if isinstance(v, float) and v != int(v):
            assert ("%.2f" % v) not in c["text"]
d2 = copy.deepcopy(data)
d2["Temperature"][0] = 120.0
d2["Impurity"] = [None] * 18
dc2 = C.data_checks(des, d2)
codes2 = {c["code"]: c for c in dc2["checks"]}
assert "factor_out_of_range" in codes2 and codes2["factor_out_of_range"]["rows"] == [1]
assert codes2["response_empty"]["level"] == "error"
d3 = copy.deepcopy(data)
d3["Yield"] = [5.0] * 18
assert any(c["code"] == "response_constant" for c in C.data_checks(des, d3)["checks"])
small = copy.deepcopy(des)
small["n_rows"] = 8
dc4 = C.data_checks(small, {k: v[:8] for k, v in data.items()})
assert any(c["code"] == "no_error_df" for c in dc4["checks"])
dsc = C.data_checks(ds, rs["data"])
assert any(c["code"] == "split_plot" and "4 whole plots" in c["text"] for c in dsc["checks"])
dmc = C.data_checks(dm, rm["data"])
assert not any(c["code"] == "mixture_sum" for c in dmc["checks"])
dm_bad = copy.deepcopy(rm["data"])
dm_bad["Resin"][2] = 0.5
assert any(c["code"] == "mixture_sum" for c in C.data_checks(dm, dm_bad)["checks"])
print("data checks ok")

# ---------------------------------------------------------------------------
# 5) facts from a report, rule checks, reduction
# ---------------------------------------------------------------------------
ext = json.loads(FT.read("synthetic_fit_report.json"))
models = M.initial_models(des)
assert set(models) == {"Yield", "Impurity"} and models["Yield"]["source"] == "Model script"
facts = F.build_facts(ext, 1, {r: m["terms"] for r, m in models.items()}, des)
fy, fi = facts
assert fy["id"] == "F1" and fy["response"] == "Yield" and fi["id"] == "F2"
assert fy["rsq"] == 0.962 and fy["n"] == 17 and fy["error_df"] == 8 and fy["model_p"] == 0.0001
assert fy["lof_p"] == 0.6656 and fy["pure_error_df"] == 2 and fy["max_rsq"] == 0.988
assert fy["unmatched"] == [] and fi["unmatched"] == [], (fy["unmatched"], fi["unmatched"])
tt = {t["term"]: t for t in fy["terms"]}
assert tt["Temperature"]["coded"] == 1 and abs(tt["Temperature"]["effect"] - 12.2) < 1e-9
assert tt["Supplier"]["p"] == 0.0008 and tt["Supplier"]["levels"][0]["level"] == "A"
assert tt["Temperature*Temperature"]["kind"] == "quadratic" and tt["Temperature*Time"]["kind"] == "interaction"
assert tt["Temperature*Catalyst"]["id"] == "F1.T6"
ti = {t["term"]: t for t in fi["terms"]}
assert ti["Temperature*Time"]["estimate"] == 0.006 and ti["Time*Catalyst"]["p"] == 0.92
assert F.parse_label("(Temperature-75)*(Time-5)") == (["Temperature", "Time"], False, "")
assert F.parse_label("Supplier[A]") == (["Supplier"], False, "A")
assert F.parse_label("Temp(60,90)") == (["Temp"], True, "")
idx = F.index(facts)
assert idx["F1.rsq"] == 0.962 and idx["F1.T1.p"] == 0.0001 and idx["F2.T8.p"] == 0.846
mf = F.for_model(facts)
assert mf[0]["terms"][0]["p"] == "<.0001" and mf[0]["terms"][0]["active"] is True and mf[0]["rsq"] == "0.962"
fc = C.fit_checks(fy, des)
assert not [c for c in fc if c["level"] in ("error", "warning")], fc
bad_fit = dict(fy, lof_p=0.01, error_df=2, studentized=[{"row": 7, "value": 3.4}])
codes = {c["code"] for c in C.fit_checks(bad_fit, des)}
assert {"lack_of_fit", "few_error_df", "outlier"} <= codes, codes
assert C.confidence(C.fit_checks(bad_fit, des))[0] == "medium"
assert C.confidence([{"level": "error", "text": "x"}])[0] == "low" and C.confidence([])[0] == "high"
assert any(c["code"] == "mixture_coefficients" for c in C.fit_checks({"response": "Hardness"}, dm))
for m in models.values():
    m["needs_fit"] = 0
props, finals = M.propose(models, facts, des, {"alpha": 0.05})
byr = {p["response"]: p for p in props}
assert byr["Yield"]["term"] == "Temperature*Catalyst" and byr["Yield"]["fact_ref"] == "F1.T6", byr["Yield"]
assert byr["Impurity"]["term"] == "Time*Catalyst" and finals == []
assert "Effect Summary" in byr["Yield"]["in_jmp"]
models, text = M.apply_decision(models, byr["Yield"], "accept")
assert "Temperature*Catalyst" not in [t["label"] for t in models["Yield"]["terms"]] and models["Yield"]["needs_fit"] == 1
assert text.startswith("Removed Temperature*Catalyst")
models, text = M.apply_decision(models, byr["Impurity"], "reject")
assert models["Impurity"]["locked"] == ["Time*Catalyst"]
props2, _ = M.propose(models, facts, des, {"alpha": 0.05})
# Supplier and Temperature*Temperature tie at p = 0.846: the higher-order term goes first
assert [p["response"] for p in props2] == ["Impurity"] and props2[0]["term"] == "Temperature*Temperature", props2
# strong heredity: a main effect stays while an interaction contains it; mixture components always stay
assert not M.removable(des["model"]["terms"][2], des["model"]["terms"], des, [])
assert not M.removable(dm["model"]["terms"][0], dm["model"]["terms"], dm, [])
assert D.heredity_violations([{"label": "A*B", "factors": ["A", "B"]}, {"label": "A", "factors": ["A"]}]) == [("A*B", "B")]
groups = M.fit_groups(models)
assert len(groups) == 2 and len(M.fit_scripts(models, des)) == 2
print("facts, rules and reduction ok")

# ---------------------------------------------------------------------------
# 6) grounding
# ---------------------------------------------------------------------------
txt, unk = G.render("Temperature matters most (p {F1.T1.p}); R2 is {F1.rsq}. {F9.rsq}", idx)
assert "p <.0001" in txt and "0.962" in txt and unk == ["F9.rsq"], (txt, unk)
assert G.stray_numbers("RSquare is {F1.rsq}, about 0.96 and the effect 12.2 units", idx) == []
assert G.stray_numbers("The slope is 4.73 per degree", idx) == ["4.73"]
assert G.stray_numbers("Run 5 at 75 C", idx) == []                    # integers are free
assert G.stray_numbers("Keep it above 1.25", idx, G.design_numbers(des)) == []   # mid of the Catalyst range
probs = G.check_claims([{"ref": "F1.T1", "claim": "active"}, {"ref": "F1.T3", "claim": "active"},
                        {"ref": "F1.T1", "claim": "negative"}, {"ref": "F1.T4", "claim": "positive"},
                        {"ref": "F1.T8", "claim": "curvature"}, {"ref": "F1.T5", "claim": "curvature"},
                        {"ref": "F7.T1", "claim": "active"}], facts, 0.05)
assert len(probs) == 5, probs           # T3 inactive, T1 positive, T4 categorical, T5 not quadratic, F7 unknown
assert G.check_settings([{"factor": "Temperature", "value": 95}], des)[0].startswith("Temperature = 95")
assert G.check_settings([{"factor": "Temperature", "value": 80}], des) == []
print("grounding ok")

# ---------------------------------------------------------------------------
# 7) the analysis flow in doea_core: load, consent, payload, replies
# ---------------------------------------------------------------------------
st0 = core.set_environment(core.new_state(), "JMP Pro", "19.1.0", "Claude")
lt = core.load_table(st0, json.dumps(info))
assert lt["ok"] == 1 and lt["n_errors"] == 0
st = lt["state_json"]
v = core.view(st)
assert jsl_ok(v) and v["stage"] == "context" and v["has_table"] == 1 and v["can_continue"] == 1
assert v["confidence"] == "medium" and "Yield" in " ".join(v["design_lines"])
assert core.needs_consent(st) == 1
pl = core.build_payload(st)
blob = json.dumps(pl)
assert pl["design"]["runs"] == 18 and "not sent" in pl["data_check"] and pl["not_sent"]
for val in data["Yield"]:
    if isinstance(val, float) and val != int(val):
        assert repr(val) not in blob, val                 # no measured values without consent
assert "Fit Model" not in blob                           # no scripts to the model
assert core.load_table(st0, json.dumps({"columns": []}))["ok"] == 0
# asked once per table: declining also counts as an answer (changeable with the button)
assert core.needs_consent(core.set_consent(st, 0, 0, 0, "Claude", "now")) == 0
assert core.needs_consent(core.new_state()) == 0

stc = core.set_consent(st, 1, 0, 0, "Claude", "2026-12-04")
assert core.needs_consent(stc) == 0
pl = core.build_payload(stc)
assert isinstance(pl["data_check"], list) and "flagged_runs" not in pl and "data_table" not in pl
assert "measured values (no consent)" in pl["not_sent"]
assert "Data sent to the model" in json.loads(stc)["decisions"][-1]
stf = core.set_consent(st, 1, 1, 0, "Claude", "now")
pl = core.build_payload(stf)
assert [x["row"] for x in pl["flagged_runs"]] == [5] and "Yield" in pl["flagged_runs"][0]
stt = core.set_consent(st, 1, 0, 1, "Claude", "now")
pl = core.build_payload(stt)
assert len(pl["data_table"]) == 18 and pl["data_table"][0]["Temperature"] == data["Temperature"][0]
assert core.set_consent(st, 0, 1, 1, "x", "now") and core.build_payload(core.set_consent(st, 0, 1, 1, "x", "now")).get("data_table") is None
assert json.loads(core.preview(stc)) == core.build_payload(stc)
# history keeps only the user's words; numbers the user wrote earlier may be repeated
hh = core.add_history("[]", "[ANALYSIS]\n{\"big\": 1}\n[USER]\nThe noise is about 0.8 %", '{"message": "ok"}')
assert json.loads(hh)[0]["content"] == "[USER]\nThe noise is about 0.8 %"
assert core.process_reply(stc, json.dumps({"message": "You expect noise of 0.8 %."}))["ok"] == 0
assert core.process_reply(stc, json.dumps({"message": "You expect noise of 0.8 %."}), "", hh)["ok"] == 1
sv = json.loads(stc)
sv["environment"]["jmp_version"] = "19.1.0"
assert core.process_reply(json.dumps(sv), json.dumps({"message": "In JMP 19.1 the report shows it."}))["ok"] == 1
# a stage this version cannot run is shown, not offered
vchk = core.view(core.advance(stc)["state_json"])
assert vchk["can_continue"] == 0 and "later version" in vchk["continue_label"], vchk["continue_label"]
assert core.view(stc)["can_continue"] == 1
# a new table resets the consent
lt2 = core.load_table(stc, json.dumps(split))
assert core.needs_consent(lt2["state_json"]) == 1

# replies
sysp = "SYSTEM"
req = core.build_request(stc, "[]", "Hello", sysp, 0, 0, 6)
assert "[ANALYSIS]" in req["flat_prompt"] and json.loads(req["messages_json"])[-1]["role"] == "user"
good = json.dumps({"message": "Thanks. What was the main goal of the experiment?",
                   "question": {"text": "What was the goal?", "answer_type": "single_choice",
                                "options": ["Maximize yield", "Reduce impurity"]},
                   "context_update": {"run_notes": ["Run 5 was lost: the reactor leaked."]}, "ready": False})
pr = core.process_reply(stc, good, "Run 5 was lost")
assert pr["ok"] == 1, pr["errors"]
s2 = json.loads(pr["state_json"])
assert s2["context"]["run_notes"] == ["Run 5 was lost: the reactor leaked."] and s2["context_turns"] == 1
assert core.view(pr["state_json"])["options"] == ["Maximize yield", "Reduce impurity"]
assert core.process_reply(stc, "no json")["ok"] == 0
assert core.process_reply(stc, '{"question": "x"}')["ok"] == 0
r_ref = core.process_reply(stc, json.dumps({"message": "R2 is {F1.rsq}."}))
assert r_ref["ok"] == 0 and "unknown fact references" in r_ref["errors"][0]
r_num = core.process_reply(stc, json.dumps({"message": "The effect is about 4.73 units."}))
assert r_num["ok"] == 0 and "4.73" in r_num["errors"][0]
assert core.process_reply(stc, json.dumps({"message": "Your limit 85.5 is ambitious."}), "yield must exceed 85.5")["ok"] == 1
# with fits in the state, references resolve and claims are checked
sf = json.loads(stc)
sf["facts"] = facts
sfj = json.dumps(sf)
ok = core.process_reply(sfj, json.dumps({"message": "Temperature is active (p {F1.T1.p}), R2 {F1.rsq}.",
                                         "claims": [{"ref": "F1.T1", "claim": "active"}, {"ref": "F1.T1", "claim": "positive"}]}))
assert ok["ok"] == 1 and "p <.0001" in ok["message"] and "0.962" in ok["message"]
assert core.process_reply(sfj, json.dumps({"message": "x", "claims": [{"ref": "F1.T3", "claim": "active"}]}))["ok"] == 0
pl = core.build_payload(sfj)
assert pl["fits"][0]["id"] == "F1" and pl["fits"][0]["terms"][5]["id"] == "F1.T6"
# stages
a = core.advance(stc)
assert a["ok"] == 1 and json.loads(a["state_json"])["stage"] == "check"
a2 = core.advance(a["state_json"])
assert a2["ok"] == 0 and "later version" in a2["error"]
# proposals as cards
sp = json.loads(sfj)
for m in sp["models"].values():
    m["needs_fit"] = 0
sp["proposals"], _ = M.propose(sp["models"], facts, sp["design"], sp["settings"])
vp = core.view(json.dumps(sp))
assert len(vp["proposals"]) == 2 and jsl_ok(vp)
ap = core.apply_proposal(json.dumps(sp), vp["proposals"][0]["id"], "accept")
assert ap["ok"] == 1 and len(json.loads(ap["state_json"])["proposals"]) == 1 and "Removed" in ap["text"]
# compact prompt for the JMP-provided model stays under its limit
hist = "[]"
for i in range(8):
    hist = core.add_history(hist, "[ANALYSIS]\n{...}\n[USER]\n" + "answer " * 40, json.dumps({"message": "m" * 300}))
req = core.build_request(sfj, hist, "next", "S" * 2500, 1, 7800, 3)
assert req["n_chars"] <= 7800, req["n_chars"]
# a big table with the whole-table consent: parts are left out, the JSON is never cut
big = json.loads(stt)
n0 = big["design"]["n_rows"]
for k in big["data"]:
    big["data"][k] = big["data"][k] * 8
big["design"]["n_rows"] = n0 * 8
reqb = core.build_request(json.dumps(big), "[]", "Start", "S" * 1500, 1, 7800, 3)
payload = reqb["user_message"].split("[ANALYSIS]\n", 1)[1].split("\n[USER]", 1)[0]
pj = json.loads(payload)
assert reqb["truncated"] == 0 and reqb["n_chars"] <= 7800 and "data_table" not in pj, reqb["n_chars"]
assert any("prompt size limit" in x for x in pj["not_sent"])
assert "data_table" in core.build_payload(json.dumps(big))          # the full payload is unchanged
up = core.ui_update(sfj, "[]", 0, "{}")
assert jsl_ok(up) and up["changed"]["checks"] == 1 and up["changed"]["table"] == 1
md = core.summary_markdown(pr["state_json"])
assert "## Checks" in md and "Run 5 was lost" in md and "What the model sees" in md
assert core.hidden_copy_script(stc, custom_script.strip()).startswith('New Table( "Custom Design - Suzuki (synthetic) (DOE Analyzer copy)", Invisible')
print("analysis flow ok")

# ---------------------------------------------------------------------------
# 8) DOE Interviewer session (fixture written by DOE Interviewer's own code)
# ---------------------------------------------------------------------------
sess = FT.read("interviewer_session.json")
im = core.import_interviewer_session(stc, sess)
assert im["ok"] == 1, im["error"]
ctx = json.loads(im["state_json"])["context"]
iv = ctx["interviewer"]
assert iv["process"].startswith("Suzuki") and iv["expected_effects"][1] == "Temperature x Catalyst interaction"
assert ctx["goal"] == "Maximize yield while keeping impurity low" and ctx["important_response"] == "Yield"
assert any("Residual Pd" in n for n in im["notes"]) and any("noise standard deviation of about 1" in n for n in im["notes"])
assert iv["factor_notes"][0]["notes"].startswith("Above 95")
assert "expected_effects" in json.dumps(core.build_payload(im["state_json"])["context"])
assert core.import_interviewer_session(stc, '{"app": "DOE Analyzer"}')["ok"] == 0
assert core.import_interviewer_session(stc, "{not json")["ok"] == 0
# imported before the table: kept when the table is loaded
pre = core.import_interviewer_session(core.new_state(), sess)
after = json.loads(core.load_table(pre["state_json"], json.dumps(info))["state_json"])
assert after["context"]["interviewer"]["process"].startswith("Suzuki") and after["context"]["goal"].startswith("Maximize")
# expected noise against JMP's RMSE
assert any(c["code"] == "noise_larger" for c in C.fit_checks(dict(fy, rmse=2.5), des, None, 1.0))
assert any(c["code"] == "noise_smaller" for c in C.fit_checks(dict(fy, rmse=0.4), des, None, 1.0))
assert not any(c["code"].startswith("noise") for c in C.fit_checks(fy, des, None, 1.0))
print("interviewer session ok")
print("ALL OK")
