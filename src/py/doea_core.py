"""
doea_core.py - DOE Analyzer core (pure functions, string in / string out)

The analysis state is OWNED BY JSL: JSL keeps it as a JSON string in its
namespace (doea_NS:state_json) and passes it to these functions. Nothing here
keeps hidden state between calls, so a session can be saved and loaded as
plain JSON and every step is reproducible.

JMP computes every statistic. This module only holds the state, renders the
chat and the view, and (later modules) checks results with rules. Values
returned to JSL are str/int and lists/dicts of those (doea_util.jsl_safe).
"""

import json
import re
import html as html_lib

from doea_util import _s, _num, _enum, loads, dumps

SCHEMA_VERSION = "1.0"
APP = "DOE Analyzer"

# The analysis path. Code decides the stage; the model only explains.
STAGES = ["load", "context", "check", "fit", "diagnose", "reduce", "interpret", "optimize", "confirm", "next"]
STAGE_LABELS = {
    "load": "Load the DOE table",
    "context": "Context",
    "check": "Data check",
    "fit": "First fit",
    "diagnose": "Diagnose",
    "reduce": "Reduce the model",
    "interpret": "Interpret",
    "optimize": "Optimize",
    "confirm": "Confirmation runs",
    "next": "Next experiment",
}

AI_DISCLAIMER = ("DOE Analyzer uses a large language model (LLM) to explain the analysis of your designed "
                 "experiment. JMP computes every statistic; the add-in checks the model's statements against "
                 "JMP's numbers, but explanations can still be wrong, incomplete or overconfident, and their "
                 "quality depends on the model you select. Think critically: check every conclusion against the "
                 "JMP reports and your process knowledge before you act on it. The add-in does not replace "
                 "statistical or engineering judgment.")

# What reaches the model. Keep this accurate.
DATA_NOTICE = ("DOE Analyzer sends to the selected model provider: the design definition (factor and response "
               "names, ranges, units, goals, limits, model terms), your answers and notes, an imported DOE Interviewer "
               "session, and, after you agree, "
               "results that JMP computed from your measured data: model statistics, effect estimates and "
               "p-values, predicted optimum settings and values, and the findings of the data checks. If you also "
               "agree, the settings and measured values of individual runs that the checks flag are sent, or, as a "
               "separate choice, the whole data table. Graphs are not sent. Use only a model and provider "
               "approved for this information. You are responsible for this choice and for what you enter.")


# ---------------------------------------------------------------------------
# state
# ---------------------------------------------------------------------------

def new_state():
    state = {
        "schema_version": SCHEMA_VERSION,
        "app": APP,
        "stage": "load",
        "turn": 0,
        "context_turns": 0,
        "ready": 0,
        "table": "",
        "design": None,
        "data": {},              # measured values: local only, sent to the model only with consent
        "stats": {},
        "context": {"goal": "", "notes": [], "important_response": "", "smallest_effect": "",
                    "run_notes": [], "interviewer": None},
        "checks": [],
        "models": {},
        "facts": [],
        "fit_checks": [],
        "fit_count": 0,
        "proposals": [],
        "next_proposal_id": 1,
        "decisions": [],
        "optimum": None,
        "optimum_checks": [],
        "confirmation": None,
        "consent": {"results": 0, "flagged_runs": 0, "data_table": 0, "table": "", "time": "", "model": ""},
        "settings": {"alpha": 0.05, "heredity": "strong"},
        "last_message": "",
        "last_question": {"text": "", "answer_type": "free_text", "options": []},
        "environment": {"jmp_product": "", "jmp_version": "", "model_name": "", "language": ""},
    }
    return dumps(state)


def _load_state(state_json):
    st = loads(state_json, {})
    base = json.loads(new_state())
    for k, v in base.items():
        if k not in st:
            st[k] = v
    for sub in ("context", "consent", "settings", "environment", "last_question"):
        if not isinstance(st.get(sub), dict):
            st[sub] = base[sub]
        for k, v in base[sub].items():
            st[sub].setdefault(k, v)
    if st.get("stage") not in STAGES:
        st["stage"] = "load"
    return st


def _dump(st):
    return dumps(st)


def set_environment(state_json, jmp_product, jmp_version, model_name="", language=""):
    """JSL passes the JMP edition (e.g. 'Pro') so checks and prompts know
    whether JMP Pro-only platforms are available, and the model in use."""
    st = _load_state(state_json)
    st["environment"] = {"jmp_product": _s(jmp_product), "jmp_version": _s(jmp_version),
                         "model_name": _s(model_name), "language": _s(language) or ui_language()}
    return _dump(st)


def is_pro(st):
    return "pro" in _s((st.get("environment") or {}).get("jmp_product")).lower()


# ---------------------------------------------------------------------------
# analysis flow: load a table, stages, consent, model decisions
# ---------------------------------------------------------------------------

def load_table(state_json, info_json):
    """Read the DOE table description from JSL. On success the analysis
    restarts on this table: design, data checks and the planned models."""
    import doea_design as D
    import doea_checks as C
    import doea_model as M
    st = _load_state(state_json)
    r = D.read_design(info_json)
    if not r["ok"]:
        return {"ok": 0, "error": r["error"], "state_json": _dump(st)}
    design = r["design"]
    keep_env = st["environment"]
    keep_ctx = st["context"] if st.get("table") == design["table"] else None
    keep_iv = (st.get("context") or {}).get("interviewer")
    st = json.loads(new_state())
    st["environment"] = keep_env
    if keep_ctx:
        st["context"] = keep_ctx
    elif keep_iv:
        st["context"]["interviewer"] = keep_iv
        st["context"]["goal"] = keep_iv.get("objective", "")
    st["table"] = design["table"]
    st["design"] = design
    st["data"] = r["data"]
    dc = C.data_checks(design, r["data"], st["settings"])
    st["checks"] = dc["checks"]
    st["stats"] = dc["stats"]
    st["models"] = M.initial_models(design)
    st["stage"] = "context"
    return {"ok": 1, "error": "", "state_json": _dump(st), "summary": D.design_summary(design),
            "n_errors": sum(1 for c in dc["checks"] if c["level"] == "error"),
            "notes": design.get("notes") or []}


def hidden_copy_script(state_json, table_script):
    import doea_design as D
    st = _load_state(state_json)
    return D.hidden_copy_script(table_script, (st.get("table") or "DOE table") + " (DOE Analyzer copy)")


def needs_consent(state_json):
    """1 when the user has not been asked yet for this table what the model may
    see. Asked once per table (before the data check); the choice can be
    changed any time with "What the model may see..."."""
    st = _load_state(state_json)
    c = st["consent"]
    return 1 if (st.get("table") and STAGES.index(st["stage"]) >= STAGES.index("context") and
                 c.get("table") != st.get("table")) else 0


def set_consent(state_json, results, flagged_runs, data_table, model_name, when):
    st = _load_state(state_json)
    st["consent"] = {"results": 1 if int(results or 0) else 0,
                     "flagged_runs": 1 if int(flagged_runs or 0) and int(results or 0) else 0,
                     "data_table": 1 if int(data_table or 0) and int(results or 0) else 0,
                     "table": st.get("table") or "", "time": _s(when), "model": _s(model_name)}
    what = ["results computed by JMP"] if st["consent"]["results"] else []
    if st["consent"]["flagged_runs"]:
        what.append("values of flagged runs")
    if st["consent"]["data_table"]:
        what.append("the whole data table")
    st["decisions"].append("Data sent to the model for table '%s': %s." % (st["consent"]["table"],
                           ", ".join(what) if what else "design definition and answers only"))
    return _dump(st)


# next stage the guide offers, and what the button says
_NEXT = {
    "context": ("check", "Continue to the data check"),
    "check": ("fit", "Continue to the first fit"),
    "fit": ("diagnose", "Continue to the diagnosis"),
    "diagnose": ("reduce", "Continue to model reduction"),
    "reduce": ("interpret", "Continue to the interpretation"),
    "interpret": ("optimize", "Continue to optimization"),
    "optimize": ("confirm", "Continue to confirmation runs"),
    "confirm": ("next", "Continue to the next experiment"),
}

# stages the add-in can run in this version (the fit runner follows once the
# probe has verified the JSL it needs)
AVAILABLE = {"load", "context", "check"}


def advance(state_json):
    """Move to the next stage if this version supports it."""
    st = _load_state(state_json)
    nxt = _NEXT.get(st["stage"])
    if not nxt:
        return {"ok": 0, "error": "This is the last stage.", "state_json": _dump(st)}
    if nxt[0] not in AVAILABLE:
        return {"ok": 0, "error": "The stage '%s' arrives in a later version of DOE Analyzer. This version reads "
                                  "the table, gathers the context and explains the data check." % STAGE_LABELS[nxt[0]],
                "state_json": _dump(st)}
    st["stage"] = nxt[0]
    st["ready"] = 0
    if nxt[0] == "reduce":
        _refresh_proposals(st)
    elif STAGES.index(nxt[0]) > STAGES.index("reduce"):
        if st.get("proposals"):
            st["decisions"].append("Moved on with %d open proposal(s) not decided." % len(st["proposals"]))
        st["proposals"] = []
    return {"ok": 1, "error": "", "state_json": _dump(st), "stage": nxt[0], "label": STAGE_LABELS[nxt[0]]}


def apply_proposal(state_json, pid, action):
    import doea_model as M
    st = _load_state(state_json)
    p = next((x for x in st["proposals"] if x["id"] == pid), None)
    if p is None:
        return {"ok": 0, "error": "proposal not found", "state_json": _dump(st)}
    st["models"], text = M.apply_decision(st["models"], p, "accept" if action == "accept" else "reject")
    st["proposals"] = [x for x in st["proposals"] if x["id"] != pid]
    if text:
        st["decisions"].append(text)
    return {"ok": 1, "error": "", "state_json": _dump(st), "text": text}


def import_interviewer_session(state_json, text):
    """Context from a DOE Interviewer session file (JSON): process, objective,
    expected effects, prior knowledge, response goals and expected noise.
    Definitions only; DOE Interviewer never holds measured values."""
    from doea_util import fmt
    st = _load_state(state_json)
    try:
        d = json.loads(text)
    except Exception as e:
        return {"ok": 0, "error": "could not read the file: %s" % e, "state_json": _dump(st)}
    if not isinstance(d, dict) or d.get("app") != "DOE Interviewer" or not isinstance(d.get("state"), dict):
        return {"ok": 0, "error": "This is not a DOE Interviewer session file.", "state_json": _dump(st)}
    s = d["state"]
    proj = s.get("project") or {}
    resp = []
    for r in s.get("responses") or []:
        if not isinstance(r, dict) or not _s(r.get("name")) or r.get("status") == "rejected":
            continue
        resp.append({k: r.get(k) for k in ("name", "goal", "lower_limit", "upper_limit", "target", "importance",
                                          "noise_sd", "measurement", "units") if r.get(k) not in (None, "", [])})
    fac = [{"name": _s(f.get("name")), "notes": _s(f.get("notes"))} for f in s.get("factors") or []
           if isinstance(f, dict) and _s(f.get("notes")) and f.get("status") != "rejected"]
    iv = {"industry": _s(proj.get("industry")), "process": _s(proj.get("process")),
          "objective": _s(proj.get("objective")), "stage": _s(proj.get("stage")),
          "expected_effects": [_s(x) for x in (s.get("constraints") or {}).get("expected_effects") or [] if _s(x)],
          "prior_knowledge": [_s(x) for x in s.get("prior_knowledge") or [] if _s(x)],
          "responses": resp, "factor_notes": fac}
    rec = s.get("recommendation") or {}
    if isinstance(rec, dict) and _s(rec.get("design_family")):
        iv["recommended_design"] = _s(rec.get("design_family"))
    st["context"]["interviewer"] = {k: v for k, v in iv.items() if v not in ("", [], None)}
    if not st["context"]["goal"] and iv["objective"]:
        st["context"]["goal"] = iv["objective"]
    ranked = sorted([r for r in resp if _num(r.get("importance")) is not None], key=lambda r: -_num(r["importance"]))
    if not st["context"]["important_response"] and len(ranked) > 1 and _num(ranked[0]["importance"]) > _num(ranked[1]["importance"]):
        st["context"]["important_response"] = ranked[0]["name"]
    notes = []
    d_names = {r["name"] for r in (st.get("design") or {}).get("responses") or []}
    if d_names:
        missing = [r["name"] for r in resp if r["name"] not in d_names]
        if missing:
            notes.append("Responses planned in the interview but not in the table: " + ", ".join(missing) + ".")
        for r in (st.get("design") or {}).get("responses") or []:
            ir = next((x for x in resp if x["name"] == r["name"]), None)
            if ir and r.get("has_limits") and ir.get("goal") and _s(ir["goal"]) != _s(r.get("goal")):
                notes.append("%s: the table's goal is %s, the interview planned %s." % (r["name"], r.get("goal"), ir["goal"]))
    for r in resp:
        if _num(r.get("noise_sd")) is not None:
            notes.append("%s: the interview expected a noise standard deviation of about %s %s; the first fit "
                         "will show whether that holds." % (r["name"], fmt(_num(r["noise_sd"])), _s(r.get("units"))))
    st["decisions"].append("Imported the DOE Interviewer session (%s)." % (iv["process"] or iv["objective"] or "no title"))
    return {"ok": 1, "error": "", "state_json": _dump(st), "notes": notes,
            "summary": "%s%s; %d expected effects, %d prior facts, %d responses" % (
                iv["process"] or "Interview", " - " + iv["objective"] if iv["objective"] else "",
                len(iv["expected_effects"]), len(iv["prior_knowledge"]), len(resp))}


def next_steps(state_json):
    """Rule-based recommendations for the next experiment (doea_next)."""
    import doea_next as N
    st = _load_state(state_json)
    checks = list(st.get("checks") or []) + list(st.get("fit_checks") or [])
    return N.next_experiment(st.get("design"), _latest_facts(st), checks, st.get("optimum_checks") or [], is_pro(st),
                             st["settings"]["alpha"])


def export_interviewer_session(state_json):
    """What was learned, as a DOE Interviewer session file (JSON text)."""
    import doea_next as N
    st = _load_state(state_json)
    if not st.get("design"):
        return ""
    return N.interviewer_session(st, next_steps(state_json) if st.get("facts") else [])


# ---------------------------------------------------------------------------
# fits and the later stages (JSL runs JMP; these functions hold the logic)
# ---------------------------------------------------------------------------

def fit_plan(state_json):
    """Fit Model scripts still to run: one per group of responses whose model
    changed (all responses before the first fit). JSL runs each script on the
    hidden copy, reads the report and calls record_fit."""
    import doea_model as M
    st = _load_state(state_json)
    todo = {r: m for r, m in (st.get("models") or {}).items() if m.get("needs_fit")}
    plan = M.fit_scripts(todo, st.get("design")) if todo else []
    return {"scripts": plan, "n": len(plan),
            "verified": 1 if __import__("doea_design").FIT_SCRIPT_VERIFIED else 0}


def _expected_sd(st, response):
    iv = (st.get("context") or {}).get("interviewer") or {}
    for r in iv.get("responses") or []:
        if r.get("name") == response:
            return _num(r.get("noise_sd"))
    return None


def _refresh_fit_checks(st):
    import doea_checks as C
    out = []
    for f in _latest_facts(st):
        out += C.fit_checks(f, st.get("design"), st["settings"], _expected_sd(st, f["response"]))
    st["fit_checks"] = out


def _refresh_proposals(st):
    import doea_model as M
    if STAGES.index(st["stage"]) < STAGES.index("reduce"):
        st["proposals"] = []
        return []
    props, finals = M.propose(st["models"], _latest_facts(st), st.get("design"), st["settings"],
                              st.get("next_proposal_id") or 1)
    st["proposals"] = props
    st["next_proposal_id"] = int(st.get("next_proposal_id") or 1) + len(props)
    for r in finals:
        st["models"][r]["final"] = 1
    return finals


def record_fit(state_json, responses_json, extraction_json, residuals_json="{}"):
    """One fit was run for these responses and its report read (format: see
    doea_facts). residuals_json: {response: [studentized residual per row]}
    when JSL could save them on the hidden copy. -> new fact sheets, checks,
    proposals."""
    import doea_facts as F
    st = _load_state(state_json)
    responses = [r for r in loads(responses_json, []) if r in (st.get("models") or {})]
    ext = loads(extraction_json, {})
    if not responses:
        return {"ok": 0, "error": "no known response in this fit", "state_json": _dump(st)}
    if not ext.get("outlines"):
        return {"ok": 0, "error": "the report could not be read", "state_json": _dump(st)}
    start = int(st.get("fit_count") or 0) + 1
    facts = F.build_facts(ext, start, {r: st["models"][r]["terms"] for r in responses}, st.get("design"))
    resid = loads(residuals_json, {})
    excluded = set((st.get("design") or {}).get("excluded_rows") or [])
    notes = []
    for f in facts:
        vals = resid.get(f["response"]) or []
        f["studentized"] = [{"row": i + 1, "value": _num(v)} for i, v in enumerate(vals)
                            if _num(v) is not None and (i + 1) not in excluded]
        if f["unmatched"]:
            notes.append("%s: report rows not matched to model terms: %s" % (f["response"], ", ".join(f["unmatched"])))
        missing = [k for k in ("summary_of_fit", "parameter_estimates") if k not in f["tables_found"]]
        if missing:
            notes.append("%s: report tables not found: %s" % (f["response"], ", ".join(missing)))
        st["models"][f["response"]]["needs_fit"] = 0
    st["facts"] = (st.get("facts") or []) + facts
    st["fit_count"] = start + len(facts) - 1
    _refresh_fit_checks(st)
    finals = _refresh_proposals(st)
    st["decisions"].append("Fit %s: %s." % (", ".join(f["id"] for f in facts), "; ".join(
        "%s with %d terms" % (f["response"], len(f["terms"])) for f in facts)))
    return {"ok": 1, "error": "", "state_json": _dump(st), "fit_ids": [f["id"] for f in facts],
            "notes": notes, "finals": finals, "n_proposals": len(st["proposals"])}


def report_notes(state_json, response):
    """Short lines for the panel on a report window: what to look at in this
    report, filled from JMP's numbers (no LLM)."""
    from doea_util import fmt, fmt_p
    st = _load_state(state_json)
    f = next((x for x in reversed(st.get("facts") or []) if x["response"] == response), None)
    if not f:
        return []
    alpha = st["settings"]["alpha"]
    out = []
    if f.get("rsq") is not None:
        out.append("Summary of Fit: RSquare %s, RSquare Adj %s, RMSE %s (noise in %s units)."
                   % (fmt(f["rsq"], 3), fmt(f.get("rsq_adj"), 3), fmt(f.get("rmse")), response))
    if f.get("model_p") is not None:
        out.append("Analysis of Variance: model p = %s - %s" % (fmt_p(f["model_p"]),
                   "the factors explain more than noise." if f["model_p"] <= alpha else
                   "no evidence that the factors matter in the tested ranges."))
    if f.get("lof_p") is not None:
        out.append("Lack Of Fit: p = %s - %s" % (fmt_p(f["lof_p"]), "the model misses something (curvature or an "
                   "interaction)." if f["lof_p"] < alpha else "no sign that the model misses something."))
    elif f.get("error_df"):
        out.append("No Lack Of Fit test: the design has no replicated runs.")
    act = [t["term"] for t in f["terms"] if t.get("p") is not None and t["p"] <= alpha]
    ina = [t["term"] for t in f["terms"] if t.get("p") is not None and t["p"] > alpha]
    if act:
        out.append("Active at p <= %s: %s." % (alpha, ", ".join(act)))
    if ina:
        out.append("Not active: %s." % ", ".join(ina))
    big = [x["row"] for x in f.get("studentized") or [] if x.get("value") is not None and abs(x["value"]) > 3]
    if big:
        out.append("Check rows %s: studentized residuals beyond 3." % ", ".join(str(r) for r in big))
    return out


# "Do it in JMP": app-written steps per stage (English menu names)
JMP_STEPS = {
    "check": ["Look through the table: missing results, typing errors, runs made at other settings.",
              "Rows > Row Selection to find rows; Rows > Exclude/Unexclude to leave a run out (and say why)."],
    "fit": ["In the DOE table, find the Model script in the Table panel (top left) and click its green triangle.",
            "The Fit Model window opens with the planned effects: click Run."],
    "diagnose": ["In the report, look at Actual by Predicted: points close to the line, no pattern.",
                 "Red triangle > Row Diagnostics > Plot Residual by Predicted, and Plot Residual by Row (run order).",
                 "Lack Of Fit (if shown): a small p-value means the model misses something.",
                 "Red triangle > Row Diagnostics > Durbin-Watson Test for a trend over the run order."],
    "reduce": ["In the report's Effect Summary, select the effect with the largest p-value that no other effect "
               "contains, then click Remove. JMP refits at once.",
               "Repeat until the remaining effects are active or needed for heredity."],
    "interpret": ["Red triangle > Factor Profiling > Profiler shows how each factor moves the response.",
                  "Drag the red lines: the curves of one factor change with the setting of another when they interact.",
                  "Parameter Estimates: the sign shows the direction of an effect."],
    "optimize": ["Prediction Profiler red triangle > Optimization and Desirability > Desirability Functions.",
                 "Then Optimization and Desirability > Maximize Desirability.",
                 "Factor Settings > Remember Settings keeps the result in the report."],
    "confirm": ["Run the process at the remembered settings, 3 times or more, spread over the usual conditions.",
                "Compare each result with the prediction interval at these settings."],
    "next": ["DOE > Augment Design on this table adds runs to the existing ones.",
             "Or plan a new design with DOE Interviewer: Export for DOE Interviewer... carries what was learned."],
}


def jmp_steps(state_json):
    st = _load_state(state_json)
    return JMP_STEPS.get(st["stage"], [])


# what the model is asked to do when a stage starts
STAGE_START = {
    "check": "We are at the data check. Explain the findings in data_check briefly and ask about the runs they flag.",
    "fit": "The first fit is done. Summarize in a few sentences how well the model fits and which terms look "
           "active, using fact references. No model changes yet.",
    "diagnose": "Explain the findings in fit_checks: lack of fit, residuals, error degrees of freedom, outliers. "
                "Say how much they weaken the conclusions.",
    "reduce": "Explain the open proposals (cards) and why removing an inactive term helps; the user decides.",
    "interpret": "Interpret the final models in the language of the process: active effects, direction and size "
                 "(effect references), interactions, curvature, practical against statistical significance. "
                 "List your claims.",
    "optimize": "Explain the best settings found by JMP's Profiler and the findings about them.",
    "confirm": "Explain the confirmation plan and how the results will be judged.",
    "next": "Explain the recommended next experiment and why.",
}


def stage_start(state_json):
    st = _load_state(state_json)
    return STAGE_START.get(st["stage"], "Continue with this stage.")


def record_optimum(state_json, optimum_json):
    """Best settings from JMP's Profiler -> checks (edge, desirability, intervals)."""
    import doea_next as N
    st = _load_state(state_json)
    opt = loads(optimum_json, {})
    st["optimum"] = opt
    st["optimum_checks"] = N.optimum_checks(opt, st.get("design"))
    return {"ok": 1, "state_json": _dump(st), "n_findings": len(st["optimum_checks"])}


def record_confirmation(state_json, results_json, n_runs=3):
    import doea_next as N
    st = _load_state(state_json)
    plan = N.confirmation_plan(st.get("optimum") or {}, n_runs)
    res = N.check_confirmation(loads(results_json, {}), plan["expect"])
    st["confirmation"] = {"plan": plan, "results": res}
    for x in res:
        st["decisions"].append("Confirmation: " + x["text"])
    return {"ok": 1, "state_json": _dump(st), "results": [x["text"] for x in res]}


# ---------------------------------------------------------------------------
# what the model sees (the ONE place that decides; keep DATA_NOTICE in line)
# ---------------------------------------------------------------------------

def _flagged_rows(st):
    rows = set()
    for c in st.get("checks") or []:
        if c["code"] in ("factor_out_of_range", "response_missing", "unusual_value", "mixture_sum", "factor_missing"):
            rows.update(c.get("rows") or [])
    for c in st.get("fit_checks") or []:
        if c["code"] == "outlier":
            rows.update(c.get("rows") or [])
    return sorted(rows)


def _row_values(st, rows):
    d = st.get("design") or {}
    cols = [f["name"] for f in d.get("factors") or []] + [r["name"] for r in d.get("responses") or []]
    data = st.get("data") or {}
    out = []
    for i in rows:
        rec = {"row": i}
        for c in cols:
            v = (data.get(c) or [])
            rec[c] = v[i - 1] if i - 1 < len(v) else None
        out.append(rec)
    return out


def build_payload(state_json):
    """The analysis section of every request: design definition and context
    always; JMP results and check findings after consent; values of flagged
    runs and the whole table only with their own consent."""
    import doea_design as D
    import doea_facts as F
    st = _load_state(state_json)
    c = st["consent"]
    ok = c.get("results") and c.get("table") == st.get("table")
    p = {
        "stage": st["stage"],
        "stage_label": STAGE_LABELS[st["stage"]],
        "jmp": ("JMP Pro " if is_pro(st) else "JMP ") + _s(st["environment"].get("jmp_version")),
        "alpha": st["settings"]["alpha"],
        "design": D.public_design(st.get("design")) if st.get("design") else None,
        "context": {k: v for k, v in st["context"].items() if v not in ("", [], None)},
        "current_models": {r: [t["label"] for t in m["terms"]] for r, m in (st.get("models") or {}).items()},
        "decisions": st["decisions"][-12:],
    }
    withheld = []
    if ok:
        p["data_check"] = [{"level": x["level"], "text": x["text"], "rows": x["rows"]} for x in st["checks"]]
        p["data_check_stats"] = st.get("stats") or {}
        latest = _latest_facts(st)
        if latest:
            p["fits"] = F.for_model(latest, st["settings"]["alpha"])
            p["fit_checks"] = [{"level": x["level"], "text": x["text"]} for x in st.get("fit_checks") or []]
        if st.get("optimum"):
            p["optimum"] = st["optimum"]
            p["optimum_checks"] = [{"level": x["level"], "text": x["text"]} for x in st.get("optimum_checks") or []]
        if st.get("confirmation"):
            p["confirmation"] = [x["text"] for x in st["confirmation"].get("results") or []]
        if st.get("proposals"):
            p["open_proposals"] = [{"id": x["id"], "title": x["title"], "detail": x["detail"]} for x in st["proposals"]]
        if c.get("data_table"):
            n = int((st.get("design") or {}).get("n_rows") or 0)
            p["data_table"] = _row_values(st, list(range(1, n + 1)))
        elif c.get("flagged_runs"):
            rows = _flagged_rows(st)
            if rows:
                p["flagged_runs"] = _row_values(st, rows)
        else:
            withheld.append("measured values (no consent)")
    else:
        if st.get("checks"):
            p["data_check"] = "%d findings, not sent: no consent for results yet" % len(st["checks"])
        withheld.append("results computed from measured data (no consent yet)")
    p["not_sent"] = withheld
    return p


def _latest_facts(st):
    latest = {}
    for f in st.get("facts") or []:
        latest[f["response"]] = f
    return list(latest.values())


def preview(state_json):
    """Exactly what the next request carries about the analysis (pretty JSON)."""
    return json.dumps(build_payload(state_json), ensure_ascii=False, indent=1)


# what is left out first when a prompt must fit the JMP-provided model's limit
_SHRINK = ["data_table", "flagged_runs", "decisions", "data_check_stats", "fit_checks", "data_check"]


def _payload_text(st_json, compact, budget=0):
    """The analysis section as JSON. With a budget (characters), parts are left
    out in the order of _SHRINK, and the model is told what was left out:
    a JSON text is never cut in the middle."""
    pl = build_payload(st_json)

    def text(p):
        if compact:
            return json.dumps(p, ensure_ascii=False, separators=(",", ":"))
        return json.dumps(p, ensure_ascii=False, indent=1)

    t = text(pl)
    for key in _SHRINK:
        if not budget or len(t) <= budget:
            break
        if key in pl:
            pl.pop(key)
            pl.setdefault("not_sent", []).append("%s (left out: prompt size limit of the selected model)" % key)
            t = text(pl)
    return t


def build_request(state_json, history_json, user_text, system_text, compact=0, max_chars=0, keep_turns=6):
    """Messages for chat APIs and one flattened prompt (JMP-provided model).
    max_chars > 0 drops history first, then cuts the prompt."""
    compact = bool(int(compact or 0))
    max_chars = int(max_chars or 0)
    keep_turns = int(keep_turns or 0)
    history = loads(history_json, [])
    budget = max(1500, max_chars - len(_s(system_text)) - len(_s(user_text)) - 400) if max_chars else 0
    user_msg = "[ANALYSIS]\n" + _payload_text(state_json, compact, budget) + "\n[USER]\n" + (_s(user_text) or "(no answer)")
    hist = history[-2 * keep_turns:] if keep_turns else []
    while hist and hist[0].get("role") != "user":
        hist = hist[1:]
    messages = [{"role": m["role"], "content": m["content"]} for m in hist]
    messages.append({"role": "user", "content": user_msg})

    def flat(hist_part):
        lines = ["[INSTRUCTIONS]", system_text]
        for m in hist_part:
            tag = "[PRIOR PROMPT]" if m["role"] == "user" else "[PRIOR RESPONSE]"
            content = m["content"]
            if m["role"] == "user" and "[USER]" in content:
                content = content.split("[USER]", 1)[1].strip()   # old analysis sections are obsolete
            lines.append(tag + " " + content)
        lines.append("[CURRENT]")
        lines.append(user_msg)
        lines.append("Reply with the JSON object only.")
        return "\n".join(lines)

    flat_prompt = flat(hist)
    truncated = 0
    if max_chars:
        while len(flat_prompt) > max_chars and hist:
            hist = hist[2:]
            flat_prompt = flat(hist)
        if len(flat_prompt) > max_chars:
            truncated = 1
            flat_prompt = flat_prompt[:max_chars]
    return {"messages_json": dumps(messages), "flat_prompt": flat_prompt, "user_message": user_msg,
            "n_chars": len(flat_prompt), "truncated": truncated}


def build_repair_request(messages_json, system_text, bad_reply, repair_template, errors_json, max_chars=0):
    errors = loads(errors_json, [])
    bad = _s(bad_reply)
    errs = "\n".join("- " + _s(e) for e in errors)
    repair_msg = repair_template.replace("{{ERRORS}}", errs).replace("{{BAD_REPLY}}", bad[:2500])
    msgs = loads(messages_json, [])
    msgs.append({"role": "assistant", "content": bad[:3000] or "(empty)"})
    msgs.append({"role": "user", "content": repair_msg})
    flat = "[INSTRUCTIONS]\n" + system_text + "\n[CURRENT]\n" + repair_msg + "\nReply with the JSON object only."
    max_chars = int(max_chars or 0)
    if max_chars and len(flat) > max_chars:
        flat = flat[:max_chars]
    return {"messages_json": dumps(msgs), "flat_prompt": flat}


def add_history(history_json, user_message, assistant_text, keep_turns=12):
    """Earlier turns keep only the user's words: every request carries the
    current [ANALYSIS] section, and old ones would repeat it (cost) and hold
    outdated fact ids."""
    h = loads(history_json, [])
    um = _s(user_message)
    if "[USER]" in um:
        um = "[USER]\n" + um.split("[USER]", 1)[1].strip()
    h.append({"role": "user", "content": um})
    h.append({"role": "assistant", "content": assistant_text})
    return dumps(h[-2 * int(keep_turns):])


# ---------------------------------------------------------------------------
# the model's reply (one JSON envelope per turn)
# ---------------------------------------------------------------------------

ANSWER_TYPES = ["free_text", "single_choice", "multi_choice", "number", "confirm"]
CONTEXT_FIELDS = ["goal", "important_response", "smallest_effect"]


def validate_envelope(obj):
    """-> (clean envelope, fatal errors, warnings)."""
    fatal, warn = [], []
    if not isinstance(obj, dict):
        return None, ["the reply is not a JSON object"], []
    msg = obj.get("message")
    if not isinstance(msg, str) or not msg.strip():
        fatal.append("'message' (text) is required")
    env = {"message": _s(msg), "question": None, "context_update": {}, "claims": [], "settings": [],
           "ready": 1 if obj.get("ready") in (True, 1, "true") else 0}
    q = obj.get("question")
    if isinstance(q, dict) and _s(q.get("text")):
        at = _enum(q.get("answer_type"), ANSWER_TYPES, "free_text")
        opts = [_s(o) for o in (q.get("options") or []) if _s(o)] if isinstance(q.get("options"), list) else []
        if at in ("single_choice", "multi_choice") and not opts:
            at = "free_text"
        env["question"] = {"text": _s(q.get("text")), "answer_type": at, "options": opts[:8]}
    elif isinstance(q, str) and q.strip():
        env["question"] = {"text": q.strip(), "answer_type": "free_text", "options": []}
    cu = obj.get("context_update")
    if isinstance(cu, dict):
        for k in CONTEXT_FIELDS:
            if _s(cu.get(k)):
                env["context_update"][k] = _s(cu[k])
        for k in ("run_notes", "notes"):
            v = cu.get(k)
            if isinstance(v, list):
                env["context_update"][k] = [_s(x) for x in v if _s(x)][:10]
            elif _s(v):
                env["context_update"][k] = [_s(v)]
    elif cu is not None:
        warn.append("context_update ignored (not an object)")
    for key in ("claims", "settings"):
        v = obj.get(key)
        if isinstance(v, list):
            env[key] = [x for x in v if isinstance(x, dict)]
        elif v is not None:
            warn.append("%s ignored (not a list)" % key)
    return env, fatal, warn


def _allowed_numbers(st, history_json="[]"):
    """Numbers the model may write as digits: design values, alpha, and every
    number the user wrote (context, earlier answers), plus the JMP version."""
    import doea_grounding as G
    extra = [st["settings"]["alpha"]]
    users = [m.get("content", "").split("[USER]", 1)[-1] for m in loads(history_json, [])
             if isinstance(m, dict) and m.get("role") == "user"]
    txt = " ".join([_s(v) for v in st["context"].values() if isinstance(v, str)] +
                   [_s(x) for k in ("notes", "run_notes") for x in st["context"].get(k) or []] +
                   users + [_s(st["environment"].get("jmp_version"))])
    extra += [x for x in (_num(t) for t in re.findall(r"[-+]?\d*\.\d+|\d+", txt)) if x is not None]
    return G.design_numbers(st.get("design"), extra)


def process_reply(state_json, reply_text, user_text="", history_json="[]"):
    """Validate and apply one reply. Fatal problems -> ok 0 + errors (the app
    asks the model to repair its reply, up to 2 times)."""
    import doea_facts as F
    import doea_grounding as G
    from doea_util import extract_json
    st = _load_state(state_json)
    obj, err = extract_json(reply_text)
    if obj is None:
        return {"ok": 0, "errors": [err], "errors_json": dumps([err]), "warnings": []}
    env, fatal, warn = validate_envelope(obj)
    if fatal:
        return {"ok": 0, "errors": fatal, "errors_json": dumps(fatal), "warnings": warn}
    facts = _latest_facts(st)
    idx = F.index(facts)
    text, unknown = G.render(env["message"], idx)
    if unknown:
        fatal.append("unknown fact references: " + ", ".join(sorted(set(unknown))) +
                     ". Use only ids from the fits in [ANALYSIS].")
    allowed = _allowed_numbers(st, history_json) + [x for x in (_num(t) for t in re.findall(r"[-+]?\d*\.\d+", _s(user_text)))
                                      if x is not None]
    stray = G.stray_numbers(env["message"], idx, allowed)
    if stray:
        fatal.append("numbers typed into the message that are not JMP results: %s. Write a fact reference "
                     "such as {F1.rsq} instead, or leave the number out." % ", ".join(stray[:6]))
    fatal += G.check_claims(env["claims"], facts, st["settings"]["alpha"])
    if fatal:
        return {"ok": 0, "errors": fatal, "errors_json": dumps(fatal), "warnings": warn}
    notes = G.check_settings(env["settings"], st.get("design"))
    ctx = st["context"]
    for k, v in env["context_update"].items():
        if isinstance(v, list):
            for x in v:
                if x not in ctx.setdefault(k, []):
                    ctx[k].append(x)
        else:
            ctx[k] = v
    st["last_message"] = text
    st["last_question"] = env["question"] or {"text": "", "answer_type": "free_text", "options": []}
    st["turn"] = int(st.get("turn") or 0) + 1
    if st["stage"] == "context":
        st["context_turns"] = int(st.get("context_turns") or 0) + 1
    st["ready"] = env["ready"]
    clean = dumps({k: v for k, v in obj.items()})
    return {"ok": 1, "errors": [], "errors_json": "[]", "warnings": warn, "notes": notes,
            "state_json": _dump(st), "clean_reply": clean, "message": text,
            "question_text": st["last_question"]["text"]}


# ---------------------------------------------------------------------------
# view model for JSL (strings / ints only)
# ---------------------------------------------------------------------------

def view(state_json):
    import doea_checks as C
    import doea_design as D
    from doea_util import jsl_safe
    st = _load_state(state_json)
    stage = st["stage"]
    idx = STAGES.index(stage)
    q = st.get("last_question") or {}
    d = st.get("design") or {}
    checks = list(st.get("checks") or []) + list(st.get("fit_checks") or []) + list(st.get("optimum_checks") or [])
    conf, why = C.confidence(checks) if d else ("", "")
    nxt = _NEXT.get(stage)
    v = {
        "stage": stage,
        "stage_label": STAGE_LABELS[stage],
        "stage_index": idx,
        "n_stages": len(STAGES),
        "progress": " ".join("\u25cf" if i <= idx else "\u25cb" for i in range(len(STAGES))),
        "stage_lines": ["%d  %s" % (i, STAGE_LABELS[s]) for i, s in enumerate(STAGES)],
        "stage_marks": ["done" if i < idx else ("now" if i == idx else "todo") for i in range(len(STAGES))],
        "table": _s(st.get("table")),
        "design_summary": D.design_summary(d) if d else "",
        "design_lines": _design_lines(d) if d else [],
        "message": _s(st.get("last_message")),
        "question_text": _s(q.get("text")),
        "answer_type": _s(q.get("answer_type")) or "free_text",
        "options": [_s(o) for o in (q.get("options") or [])],
        "turn": int(st.get("turn") or 0),
        "check_levels": [c["level"] for c in checks],
        "check_texts": [c["text"] for c in checks],
        "n_check_errors": sum(1 for c in checks if c["level"] == "error"),
        "n_check_warnings": sum(1 for c in checks if c["level"] == "warning"),
        "confidence": conf,
        "confidence_reason": why,
        "proposals": [{"id": p["id"], "title": p["title"], "detail": p["detail"], "in_jmp": p.get("in_jmp", "")}
                      for p in st.get("proposals") or []],
        "consent_text": _consent_text(st),
        "continue_label": (nxt[1] if nxt[0] in AVAILABLE else nxt[1] + " (arrives in a later version)") if nxt else "",
        "can_continue": 1 if (nxt and d and stage != "load" and nxt[0] in AVAILABLE) else 0,
        "ready": int(st.get("ready") or 0),
        "disclaimer": AI_DISCLAIMER,
        "data_notice": DATA_NOTICE,
        "model_name": _s((st.get("environment") or {}).get("model_name")),
        "has_table": 1 if d else 0,
        "jmp_steps": JMP_STEPS.get(stage, []),
    }
    return jsl_safe(v)


def _design_lines(d):
    from doea_util import fmt
    lines = []
    for f in d.get("factors") or []:
        if f.get("low") is not None and f.get("high") is not None:
            rng = "%s to %s" % (fmt(f["low"]), fmt(f["high"]))
        else:
            rng = ", ".join(_s(x) for x in f.get("levels") or [])
        lines.append("Factor  %s  (%s%s)  %s%s" % (f["name"], f["role"].lower(),
                                                   ", hard to change" if f.get("changes") != "Easy" else "",
                                                   rng, " " + f["units"] if f.get("units") else ""))
    for r in d.get("responses") or []:
        lim = []
        if r.get("lower") is not None:
            lim.append("lower " + fmt(r["lower"]))
        if r.get("target") is not None:
            lim.append("target " + fmt(r["target"]))
        if r.get("upper") is not None:
            lim.append("upper " + fmt(r["upper"]))
        lines.append("Response  %s  (%s%s)" % (r["name"], (r.get("goal") or "no goal").lower(),
                                               ", " + ", ".join(lim) if lim else ""))
    m = d.get("model") or {}
    if m.get("ok"):
        lines.append("Planned model: " + ", ".join(t["label"] for t in m.get("terms") or []))
    return lines


def _consent_text(st):
    c = st["consent"]
    if not st.get("table"):
        return ""
    if not (c.get("results") and c.get("table") == st.get("table")):
        return "Sent to the model: design definition and your answers. Results: not yet (you are asked first)."
    parts = ["design definition, your answers, results computed by JMP"]
    if c.get("data_table"):
        parts.append("the whole data table")
    elif c.get("flagged_runs"):
        parts.append("values of flagged runs")
    return "Sent to the model: " + ", ".join(parts) + "."


_SECTION_KEYS = {
    "header": ["stage", "stage_label", "stage_index", "progress", "table"],
    "stages": ["stage_lines", "stage_marks"],
    "question": ["question_text", "answer_type", "options", "turn"],
    "table": ["table", "design_summary", "design_lines", "consent_text"],
    "checks": ["check_levels", "check_texts", "confidence", "confidence_reason"],
    "proposals": ["proposals"],
    "actions": ["continue_label", "can_continue", "ready", "has_table", "jmp_steps"],
}


def _sig(obj):
    import hashlib
    return hashlib.md5(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def ui_update(state_json, chat_json, pending, sigs_json):
    """Returns {"view", "changed": {section: 0/1}, "sigs": {...}, "chat_html"}.
    chat_html is "" when the chat is unchanged, so JMP skips reloading it."""
    old = loads(sigs_json, {})
    v = view(state_json)
    sigs, changed = {}, {}
    for sec, keys in _SECTION_KEYS.items():
        sigs[sec] = _sig([v.get(k) for k in keys])
        changed[sec] = 0 if old.get(sec) == sigs[sec] else 1
    sigs["chat"] = _sig([chat_json, int(pending or 0)])
    changed["chat"] = 0 if old.get("chat") == sigs["chat"] else 1
    return {"view": v, "changed": changed, "sigs": sigs,
            "chat_html": render_chat_html(chat_json, pending) if changed["chat"] else ""}


# ---------------------------------------------------------------------------
# summary (Markdown)
# ---------------------------------------------------------------------------

def summary_markdown(state_json):
    import doea_checks as C
    st = _load_state(state_json)
    d = st.get("design") or {}
    out = ["# DOE Analyzer - summary", ""]
    if not d:
        return "\n".join(out + ["No DOE table loaded."])
    import doea_design as D
    out += ["**Table:** %s  " % st["table"], "**Design:** %s  " % D.design_summary(d),
            "**Model used for explanations:** %s  " % (st["environment"].get("model_name") or "none"),
            "**JMP:** %s %s" % (st["environment"].get("jmp_product"), st["environment"].get("jmp_version")), ""]
    out += ["## Design", ""] + ["- " + x for x in _design_lines(d)] + [""]
    ctx = st["context"]
    if any(ctx.get(k) for k in ("goal", "important_response", "smallest_effect", "run_notes", "notes")):
        out += ["## Context", ""]
        for k, lab in (("goal", "Goal"), ("important_response", "Most important response"),
                       ("smallest_effect", "Smallest effect that matters")):
            if ctx.get(k):
                out.append("- %s: %s" % (lab, ctx[k]))
        for x in (ctx.get("run_notes") or []) + (ctx.get("notes") or []):
            out.append("- " + x)
        out.append("")
    checks = list(st.get("checks") or []) + list(st.get("fit_checks") or [])
    conf, why = C.confidence(checks)
    out += ["## Checks (rule-based, independent of the LLM)", "", "Confidence: **%s** - %s" % (conf, why), ""]
    out += ["- %s: %s" % (c["level"].upper(), c["text"]) for c in checks] + [""]
    if st.get("models"):
        out += ["## Current models", ""]
        for r, m in st["models"].items():
            out.append("- %s: %s (%s)" % (r, ", ".join(t["label"] for t in m["terms"]), m.get("source", "")))
        out.append("")
    latest = _latest_facts(st)
    if latest:
        from doea_util import fmt, fmt_p
        alpha = st["settings"]["alpha"]
        out += ["## Fits (computed by JMP)", ""]
        for f in latest:
            act = [t["term"] for t in f["terms"] if t.get("p") is not None and t["p"] <= alpha]
            out.append("- %s (%s): RSquare %s, RSquare Adj %s, RMSE %s%s; active at p <= %s: %s" % (
                f["response"], f["id"], fmt(f.get("rsq"), 3), fmt(f.get("rsq_adj"), 3), fmt(f.get("rmse")),
                ", lack of fit p = " + fmt_p(f["lof_p"]) if f.get("lof_p") is not None else "", alpha,
                ", ".join(act) or "none"))
        out.append("")
    if st.get("optimum"):
        from doea_util import fmt
        o = st["optimum"]
        out += ["## Best settings (JMP Profiler)", ""]
        out += ["- %s = %s" % (k, fmt(v) if isinstance(v, (int, float)) else v) for k, v in (o.get("settings") or {}).items()]
        for r, pr in (o.get("predictions") or {}).items():
            out.append("- predicted %s: %s (interval %s to %s)" % (r, fmt(pr.get("value")), fmt(pr.get("lower")),
                                                                  fmt(pr.get("upper"))))
        out.append("")
    if latest:
        out += ["## Next experiment (rule-based)", ""] + ["- **%s**: %s %s" % (x["title"], x["why"], x["how"])
                                                          for x in next_steps(_dump(st))] + [""]
    if st.get("decisions"):
        out += ["## Decisions", ""] + ["- " + x for x in st["decisions"]] + [""]
    out += ["## AI use", "", AI_DISCLAIMER, "", "**What the model sees:** " + DATA_NOTICE, "",
            "**Sent in this analysis:** " + (_consent_text(st) or "nothing yet")]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# chat (HTML page shown in JMP's Web Browser Box)
# ---------------------------------------------------------------------------

CHAT_CSS = """
:root{--brand:#0f6b5c;--ink:#1f2328;--muted:#5b6672;--line:#e1e5ea}
*{box-sizing:border-box}
body{font-family:"Segoe UI",-apple-system,Helvetica,Arial,sans-serif;font-size:13px;color:var(--ink);
background:#f4f6f8;margin:0;padding:16px 16px 8px 16px;line-height:1.5}
.row{display:flex;align-items:flex-start;margin:0 0 14px 0}
.row.user{justify-content:flex-end}
.row.system{justify-content:center}
.avatar{flex:0 0 30px;width:30px;height:30px;border-radius:50%;background:var(--brand);color:#fff;
font-weight:700;font-size:11px;letter-spacing:.3px;display:flex;align-items:center;justify-content:center;
margin:2px 9px 0 0;box-shadow:0 1px 2px rgba(0,0,0,.15)}
.bubble{max-width:80%;padding:10px 13px;border-radius:14px;box-shadow:0 1px 2px rgba(16,24,40,.06)}
.assistant .bubble{background:#fff;border:1px solid var(--line);border-top-left-radius:4px}
.user .bubble{background:var(--brand);color:#fff;border-top-right-radius:4px}
.system .bubble{background:transparent;box-shadow:none;color:var(--muted);font-size:12px;text-align:center;
max-width:88%;padding:4px 10px;border:1px dashed #cfd6de;border-radius:10px}
.system .bubble.problem{border:1px solid #f0c2c2;background:#fff5f5;color:#8a1f1f}
.who{font-size:11px;font-weight:600;color:var(--muted);margin-bottom:3px}
.user .who{color:#d3ece6;text-align:right}
.q{margin-top:9px;padding:8px 11px;background:#e9f5f2;border-left:3px solid var(--brand);border-radius:6px;
font-weight:600;color:#0d4a40}
.q p{margin:0}
p{margin:3px 0}ul,ol{margin:4px 0 4px 18px;padding:0}li{margin:1px 0}
strong,b{color:inherit}
code{background:#eef1f4;padding:0 4px;border-radius:4px;font-size:12px}
.user code{background:rgba(255,255,255,.2)}
table{border-collapse:collapse;margin:6px 0}td,th{border:1px solid var(--line);padding:3px 7px}
th{background:#f4f6f8}
.typing .bubble{color:var(--muted);font-style:italic}
.dots span{display:inline-block;width:7px;height:7px;margin:0 2px;border-radius:50%;background:#8c959f;
animation:doeablink 1.2s infinite ease-in-out}
.dots span:nth-child(2){animation-delay:.2s}.dots span:nth-child(3){animation-delay:.4s}
@keyframes doeablink{0%,80%,100%{opacity:.2}40%{opacity:1}}
"""

_LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s")


def _list_spacing(text):
    """Models often start or end a list without a blank line; Markdown needs one
    before the first item and after the last, but not between items."""
    out, prev = [], ""
    for line in text.split("\n"):
        is_item = bool(_LIST_ITEM.match(line))
        prev_item = bool(_LIST_ITEM.match(prev))
        if out and line.strip() and prev.strip() and is_item != prev_item and not (prev_item and line.startswith("  ")):
            out.append("")
        out.append(line)
        prev = line
    return "\n".join(out)


_MD = {"conv": None, "tried": False}


def _md(text):
    text = _list_spacing(_s(text))
    try:
        if not _MD["tried"]:
            _MD["tried"] = True
            import markdown  # noqa
            _MD["conv"] = markdown.Markdown(extensions=["tables", "sane_lists", "nl2br"])
        if _MD["conv"] is None:
            raise ImportError("markdown not installed")
        out = _MD["conv"].convert(text)
        _MD["conv"].reset()
        return out
    except Exception:
        # minimal renderer: **bold**, *italic*, `code`, bullet lines (text is already escaped)
        lines, out, in_ul = text.split("\n"), [], False
        for ln in lines:
            ln2 = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", ln)
            ln2 = re.sub(r"(?<!\*)\*(?!\s)(.+?)\*", r"<i>\1</i>", ln2)
            ln2 = re.sub(r"`(.+?)`", r"<code>\1</code>", ln2)
            if re.match(r"^\s*[-*]\s+", ln):
                if not in_ul:
                    out.append("<ul>")
                    in_ul = True
                out.append("<li>" + re.sub(r"^\s*[-*]\s+", "", ln2) + "</li>")
            else:
                if in_ul:
                    out.append("</ul>")
                    in_ul = False
                out.append(ln2 + "<br>")
        if in_ul:
            out.append("</ul>")
        return "<p>" + "".join(out) + "</p>"


def render_chat_html(chat_json, pending=0):
    """chat_json: list of {role: user|assistant|system, text, question?, html?}.
    pending=1 adds an animated 'thinking' bubble."""
    chat = loads(chat_json, [])
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'><style>", CHAT_CSS, "</style></head><body>"]
    avatar = "<div class='avatar'>DOE</div>"
    for i, m in enumerate(chat):
        role = m.get("role", "assistant")
        if role not in ("user", "assistant", "system"):
            role = "assistant"
        anchor = " id='latest'" if (i == len(chat) - 1 and not pending) else ""
        body = m.get("html")
        if body is None:
            body = _message_html(m)
        if role == "user":
            out.append("<div class='row user'%s><div class='bubble'><div class='who'>You</div><p>%s</p></div></div>"
                       % (anchor, body))
        elif role == "system":
            cls = "bubble problem" if _s(m.get("text")).startswith("Problem:") else "bubble"
            out.append("<div class='row system'%s><div class='%s'>%s</div></div>" % (anchor, cls, body))
        else:
            out.append("<div class='row assistant'%s>%s<div class='bubble'><div class='who'>DOE Analyzer</div>%s"
                       "</div></div>" % (anchor, avatar, body))
    if pending:
        out.append("<div class='row assistant typing' id='latest'>%s<div class='bubble'><div class='who'>"
                   "DOE Analyzer</div><span class='dots'><span></span><span></span><span></span></span>"
                   " thinking ...</div></div>" % avatar)
    out.append("<script>var e=document.getElementById('latest');if(e){e.scrollIntoView();}</script>")
    out.append("</body></html>")
    return "".join(out)


def _message_html(m):
    """Body HTML of one chat message (cached in the entry as 'html')."""
    role = m.get("role", "assistant")
    text = _s(m.get("text"))
    if role == "user":
        return html_lib.escape(text).replace("\n", "<br>")
    body = _md(html_lib.escape(text, quote=False))
    if role != "system" and _s(m.get("question")):
        body += "<div class='q'>" + _md(html_lib.escape(_s(m.get("question")), quote=False)) + "</div>"
    return body


def add_chat(chat_json, role, text, question=""):
    chat = loads(chat_json, [])
    m = {"role": role, "text": _s(text), "question": _s(question)}
    m["html"] = _message_html(m)
    chat.append(m)
    return dumps(chat)


# ---------------------------------------------------------------------------
# session files
# ---------------------------------------------------------------------------

def make_session(state_json, chat_json, history_json, model_name=""):
    return json.dumps({
        "app": APP, "schema_version": SCHEMA_VERSION, "model_name": model_name,
        "state": json.loads(state_json), "chat": loads(chat_json, []),
        "history": loads(history_json, []),
    }, ensure_ascii=False, indent=1)


def read_session(text):
    try:
        d = json.loads(text)
        if d.get("app") != APP:
            return {"ok": 0, "error": "not a DOE Analyzer session file"}
        st = _load_state(json.dumps(d.get("state", {})))
        return {"ok": 1, "error": "", "state_json": _dump(st),
                "chat_json": json.dumps(d.get("chat", []), ensure_ascii=False),
                "history_json": json.dumps(d.get("history", []), ensure_ascii=False)}
    except Exception as e:
        return {"ok": 0, "error": "could not read session: %s" % e}


# ---------------------------------------------------------------------------
# environment: settings folder, packages, temp folder, language
# ---------------------------------------------------------------------------

def _app_dir(name):
    import os
    import sys
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.path.expanduser("~/.config")
    return os.path.join(base, name)


def config_dir():
    """Per-user folder for the model table (API keys) and sessions, outside the
    add-in folder so updates never overwrite it.
    Windows: %APPDATA%/DOE Analyzer ; macOS: ~/Library/Application Support/DOE Analyzer"""
    import os
    path = _app_dir("DOE Analyzer")
    os.makedirs(os.path.join(path, "sessions"), exist_ok=True)
    return path.replace("\\", "/") + "/"


def interviewer_sessions_dir():
    """DOE Interviewer's sessions folder ('' if it does not exist)."""
    import os
    p = os.path.join(_app_dir("DOE Interviewer"), "sessions")
    return p.replace("\\", "/") + "/" if os.path.isdir(p) else ""


def interviewer_models():
    """Path of DOE Interviewer's model table ('' if there is none)."""
    import os
    p = os.path.join(_app_dir("DOE Interviewer"), "model_list.jmp")
    return p.replace("\\", "/") if os.path.isfile(p) else ""


def copy_interviewer_models(dest_dir):
    """Copy DOE Interviewer's model table into the Analyzer's settings folder
    (first start only; an existing table is never overwritten). Returns 1/0.
    The Interviewer's connector names (doei_*) are mapped to doea_* when the
    table is read (config.jsl)."""
    import os
    import shutil
    src = interviewer_models()
    dst = os.path.join(_s(dest_dir), "model_list.jmp")
    if not src or os.path.exists(dst):
        return 0
    try:
        shutil.copyfile(src, dst)
        return 1
    except Exception:
        return 0


def connector_name(python_file):
    """Model tables copied from DOE Interviewer name its connectors doei_*;
    the Analyzer ships the same connectors as doea_*."""
    n = _s(python_file)
    return "doea_" + n[5:] if n.lower().startswith("doei_") else n


# Oldest versions the connectors work with (all add-ins share JMP's Python,
# so another add-in may have installed an older one).
MIN_VERSIONS = {"openai": "1.66.0", "anthropic": "0.40.0", "google-genai": "1.0.0", "markdown": "3.0"}


def _vtuple(v):
    parts = []
    for p in re.split(r"[.+-]", _s(v)):
        m = re.match(r"\d+", p)
        if not m:
            break
        parts.append(int(m.group(0)))
    return tuple(parts) or (0,)


def package_status(pkg, pinned=""):
    """{'installed': 1/0, 'version', 'ok': 1 if installed and new enough,
    'minimum', 'install_spec': what to install/update to}."""
    pkg = _s(pkg)
    if pkg in ("", ".", "none"):
        return {"installed": 1, "version": "", "ok": 1, "minimum": "", "install_spec": ""}
    minimum = MIN_VERSIONS.get(pkg.lower(), "")
    pin = _s(pinned) if _s(pinned) not in (".",) else ""
    if pin and minimum and _vtuple(pin) < _vtuple(minimum):
        pin = ""
    spec = pkg + ("==" + pin if pin else (">=" + minimum if minimum else ""))
    try:
        from importlib.metadata import version, PackageNotFoundError
        try:
            ver = version(pkg)
        except PackageNotFoundError:
            return {"installed": 0, "version": "", "ok": 0, "minimum": minimum, "install_spec": spec}
    except Exception as e:
        return {"installed": 0, "version": "", "ok": 0, "minimum": minimum, "install_spec": spec, "error": str(e)}
    ok = 1 if (not minimum or _vtuple(ver) >= _vtuple(minimum)) else 0
    return {"installed": 1, "version": ver, "ok": ok, "minimum": minimum, "install_spec": spec}


def install_help(spec):
    """Text shown when installing a package from JMP fails."""
    return ("JMP could not install the Python package %s. This usually means the company network blocks "
            "downloads from pypi.org.\n\n"
            "Options:\n"
            "1. Ask IT to allow pypi.org / files.pythonhosted.org for JMP, or set a proxy for the current user "
            "(environment variable HTTPS_PROXY=http://proxy:port), then restart JMP.\n"
            "2. IT can install it once into JMP's Python. In JMP, run this in a script window:\n"
            "   Python Submit(\"from jmputils import jpip; jpip('install', '%s')\");\n"
            "3. Offline: download the wheel files on another PC (pip download %s) and install them with jpip "
            "from that folder.\n\n"
            "The JMP-provided model and local models (Ollama, LM Studio) do not need this package."
            % (spec, spec, spec))


def safe_temp_dir(jmp_temp):
    """Folder for the chat page. Paths with special characters (e.g. an umlaut
    in the user name) or spaces can fail in JMP's browser box, so fall back to
    a plain ASCII folder without spaces."""
    import os
    import sys
    import tempfile

    def plain(p):
        return p and all(ord(ch) < 128 for ch in p) and " " not in p

    cands = [_s(jmp_temp)]
    if sys.platform.startswith("win"):
        for env in ("PUBLIC", "ProgramData", "SystemDrive"):
            base = os.environ.get(env, "")
            if base:
                cands.append(os.path.join(base if env != "SystemDrive" else base + os.sep, "DOEAnalyzer_tmp"))
    else:
        cands.append("/tmp/doea_%s" % (os.getuid() if hasattr(os, "getuid") else "user"))
    cands.append(tempfile.gettempdir())
    for c in cands:
        c = c.replace("\\", "/")
        if not plain(c):
            continue
        try:
            os.makedirs(c, exist_ok=True)
            test = os.path.join(c, "doea_write_test.txt")
            with open(test, "w") as f:
                f.write("ok")
            os.remove(test)
            return c.rstrip("/") + "/"
        except Exception:
            continue
    return _s(jmp_temp)


def ui_language():
    """Best guess of the user's language, e.g. 'de'."""
    import locale
    import os
    for v in (os.environ.get("LANG", ""), (locale.getlocale()[0] or "") if hasattr(locale, "getlocale") else ""):
        m = re.match(r"([A-Za-z]{2})", _s(v))
        if m and m.group(1).lower() != "c":
            return m.group(1).lower()
    try:
        import ctypes
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return {0x07: "de", 0x09: "en", 0x0C: "fr", 0x0A: "es", 0x10: "it", 0x11: "ja", 0x04: "zh",
                0x12: "ko"}.get(lcid & 0xFF, "")
    except Exception:
        return ""
