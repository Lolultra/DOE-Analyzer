"""
doea_next.py - rules for the last stages: optimum, confirmation, next experiment

Pure functions on JMP's results; the report reader fills the inputs once the
Profiler scripts are verified.

optimum = {"settings": {factor: value},
           "predictions": {response: {"value", "lower", "upper"}},   # prediction interval
           "desirability": 0..1 or None}

- optimum_checks: settings on the edge of the tested region, low desirability,
  prediction intervals wider than the response limits
- confirmation_plan / check_confirmation: how many confirmation runs, and
  whether their mean falls inside JMP's prediction interval
- next_experiment: what to do next, from the fits, the checks and the design
- interviewer_session: the findings as a DOE Interviewer session file for
  planning the next design
"""

import json

from doea_util import _num, _s, fmt, fmt_p


def _f(level, code, text, response=""):
    return {"level": level, "code": code, "text": text, "rows": [], "response": response}


# ---------------------------------------------------------------------------
# optimum
# ---------------------------------------------------------------------------

def optimum_checks(optimum, design, edge_share=0.02):
    """edge_share: a setting within 2 % of the range from its low or high end
    counts as 'on the edge'."""
    out = []
    fs = {f["name"]: f for f in (design or {}).get("factors") or []}
    for name, v in ((optimum or {}).get("settings") or {}).items():
        f, x = fs.get(name), _num(v)
        if not f or x is None or f.get("low") is None or f["role"] == "Mixture":
            continue
        span = f["high"] - f["low"]
        if span <= 0:
            continue
        if x < f["low"] - 1e-9 * span or x > f["high"] + 1e-9 * span:
            out.append(_f("error", "optimum_outside", "The proposed setting %s = %s lies outside the tested range "
                          "(%s to %s): that is extrapolation." % (name, fmt(x), fmt(f["low"]), fmt(f["high"]))))
        elif x - f["low"] <= edge_share * span or f["high"] - x <= edge_share * span:
            end = "low" if x - f["low"] <= edge_share * span else "high"
            out.append(_f("warning", "optimum_on_edge", "The best setting of %s is at the %s end of the tested "
                          "range (%s). The true optimum may lie beyond it: the next experiment should extend this "
                          "range." % (name, end, fmt(x))))
    d = (optimum or {}).get("desirability")
    if d is not None and _num(d) is not None and _num(d) < 0.5:
        out.append(_f("warning", "low_desirability", "Overall desirability %s: the goals of the responses conflict, "
                      "or the limits cannot be reached in the tested region." % fmt(_num(d), 3)))
    rs = {r["name"]: r for r in (design or {}).get("responses") or []}
    for name, p in ((optimum or {}).get("predictions") or {}).items():
        r = rs.get(name)
        lo, hi = _num((p or {}).get("lower")), _num((p or {}).get("upper"))
        if not r or lo is None or hi is None:
            continue
        if r.get("lower") is not None and r.get("upper") is not None and (hi - lo) > (r["upper"] - r["lower"]):
            out.append(_f("warning", "wide_interval", "%s: the prediction interval at the optimum (%s to %s) is wider "
                          "than the window between the response limits: single runs can fall outside the limits."
                          % (name, fmt(lo), fmt(hi)), name))
        if r.get("goal") == "Maximize" and r.get("lower") is not None and lo < r["lower"]:
            out.append(_f("info", "may_miss_limit", "%s: the lower end of the prediction interval (%s) is below the "
                          "lower limit %s." % (name, fmt(lo), fmt(r["lower"])), name))
        if r.get("goal") == "Minimize" and r.get("upper") is not None and hi > r["upper"]:
            out.append(_f("info", "may_miss_limit", "%s: the upper end of the prediction interval (%s) is above the "
                          "upper limit %s." % (name, fmt(hi), fmt(r["upper"])), name))
    return out


# ---------------------------------------------------------------------------
# confirmation runs
# ---------------------------------------------------------------------------

def confirmation_plan(optimum, n_runs=3):
    """Settings, number of runs and what to compare with (JMP's prediction
    interval for one run; the mean of n runs should fall inside it)."""
    n = max(2, int(n_runs or 3))
    preds = (optimum or {}).get("predictions") or {}
    return {
        "n_runs": n,
        "settings": dict((optimum or {}).get("settings") or {}),
        "expect": {r: {"value": p.get("value"), "lower": p.get("lower"), "upper": p.get("upper")}
                   for r, p in preds.items()},
        "text": ("Run the process %d times at the settings below, spread over the usual conditions (not all in a "
                 "row), and enter the results. Each result is compared with the prediction interval JMP gives at "
                 "these settings." % n),
    }


def check_confirmation(results, expect):
    """results: {response: [values]}; expect: {response: {value, lower, upper}}.
    -> [{"response", "mean", "n", "inside", "text"}]"""
    out = []
    for r, vals in (results or {}).items():
        xs = [x for x in (_num(v) for v in vals or []) if x is not None]
        e = (expect or {}).get(r) or {}
        lo, hi = _num(e.get("lower")), _num(e.get("upper"))
        if not xs or lo is None or hi is None:
            continue
        m = sum(xs) / len(xs)
        outside = [x for x in xs if not (lo <= x <= hi)]
        inside = lo <= m <= hi
        if inside and not outside:
            text = "%s: all %d confirmation results lie inside the prediction interval (%s to %s). The model is " \
                   "confirmed at these settings." % (r, len(xs), fmt(lo), fmt(hi))
        elif inside:
            text = "%s: the mean lies inside the prediction interval, but %d of %d results fall outside. Check " \
                   "those runs." % (r, len(outside), len(xs))
        else:
            text = "%s: the mean of the confirmation runs lies outside the prediction interval (%s to %s). The " \
                   "model does not hold at these settings: check for changes in the process, or a missing term." \
                   % (r, fmt(lo), fmt(hi))
        out.append({"response": r, "mean": m, "n": len(xs), "inside": 1 if inside and not outside else 0, "text": text})
    return out


# ---------------------------------------------------------------------------
# next experiment
# ---------------------------------------------------------------------------

SCREENING_TYPES = ("Screening Design", "Definitive Screening Design")


def next_experiment(design, facts, checks, optimum_findings=(), is_pro=False, alpha=0.05):
    """Ordered recommendations [{"code", "title", "why", "how"}] - the first is the main one."""
    d = design or {}
    recs = []
    codes = {c["code"] for c in list(checks or []) + list(optimum_findings or [])}
    dtype = d.get("design_type") or ""
    active, inactive_main = set(), set()
    for f in facts or []:
        for t in f.get("terms") or []:
            p = t.get("p")
            if p is None:
                continue
            if p <= alpha:
                active.add(t["term"])
            elif t["kind"] == "main":
                inactive_main.add(t["term"])
    main_terms = {t["term"] for f in facts or [] for t in f.get("terms") or [] if t["kind"] == "main"}
    inactive_everywhere = sorted(x for x in inactive_main
                                 if not any(x in a.split("*") for a in active))
    has_quadratic = any(t["kind"] == "quadratic" for f in facts or [] for t in f.get("terms") or [])

    if "lack_of_fit" in codes and not has_quadratic:
        recs.append({"code": "augment_rsm", "title": "Augment the design to a response surface",
                     "why": "Lack of fit with a model without quadratic terms: the response probably bends.",
                     "how": "DOE > Augment Design on this table, add the quadratic terms and axial runs."})
    if "optimum_on_edge" in codes or "optimum_outside" in codes:
        recs.append({"code": "shift_range", "title": "Extend the range where the optimum lies at the edge",
                     "why": "The best settings sit at the end of the tested range; better settings may lie beyond.",
                     "how": "Plan a new design (DOE Interviewer) around the current best point with the range moved "
                            "or widened, within safe operating limits."})
    if dtype in SCREENING_TYPES and active:
        keep = sorted(x for x in main_terms if x not in inactive_everywhere)
        recs.append({"code": "refine_active", "title": "Optimize the active factors",
                     "why": "Screening found the factors that matter: %s." % (", ".join(keep) or "see the fits"),
                     "how": "Drop the inactive factors (%s) at a convenient setting and plan a response surface "
                            "design in the active ones (DOE Interviewer, stage optimization)."
                            % (", ".join(inactive_everywhere) or "none")})
    if codes & {"few_error_df", "no_error_df", "no_lof_test", "no_pure_error"}:
        recs.append({"code": "replicate", "title": "Add replicated runs",
                     "why": "Too few error degrees of freedom or no replicates: tests are weak and lack of fit cannot "
                            "be checked.",
                     "how": "DOE > Augment Design, add replicates or centre points (3 to 4)."})
    if "noise_larger" in codes or "low_rsq" in codes:
        recs.append({"code": "measurement", "title": "Look at the noise before the next design",
                     "why": "More variation than expected: effects are hard to see.",
                     "how": "Check the measurement system (repeatability) and the process stability, then plan "
                            "more runs or replicates."})
    if is_pro and len(d.get("responses") or []) >= 1 and all((r.get("has_limits") for r in d.get("responses") or [])):
        recs.append({"code": "bayes_opt", "title": "Alternative in JMP Pro: Bayesian Optimization",
                     "why": "Goals and limits are set for every response, and the existing runs can be reused.",
                     "how": "Analyze > Specialized Modeling > Bayesian Optimization proposes the next batch of runs "
                            "and tells when the goals are met."})
    if not recs:
        recs.append({"code": "confirm_and_document", "title": "Confirm and document",
                     "why": "The model fits, the optimum lies inside the tested region and the checks found no "
                            "problem.",
                     "how": "Run the confirmation runs, then document settings, model and limits."})
    return recs


# ---------------------------------------------------------------------------
# hand-off to DOE Interviewer
# ---------------------------------------------------------------------------

def interviewer_session(state, recs=()):
    """A DOE Interviewer session file (JSON text) that carries what was learned:
    factors with their ranges, responses with goals and the measured noise,
    active effects as expected effects, findings as prior knowledge."""
    d = state.get("design") or {}
    ctx = state.get("context") or {}
    iv = ctx.get("interviewer") or {}
    facts = {}
    for f in state.get("facts") or []:
        facts[f["response"]] = f
    alpha = float((state.get("settings") or {}).get("alpha") or 0.05)
    factors = []
    for f in d.get("factors") or []:
        role = f["role"] if f["role"] in ("Continuous", "Discrete Numeric", "Categorical", "Mixture") else "Continuous"
        factors.append({"name": f["name"], "type": role, "units": f.get("units") or "", "low": f.get("low"),
                        "high": f.get("high"), "levels": f.get("levels") or [], "changes": f.get("changes") or "Easy",
                        "source": "user", "status": "accepted",
                        "notes": "Range of the analysed experiment '%s'." % (state.get("table") or "")})
    responses, expected, prior = [], [], []
    for r in d.get("responses") or []:
        fa = facts.get(r["name"]) or {}
        responses.append({"name": r["name"], "units": r.get("units") or "", "goal": r.get("goal") or "Maximize",
                          "lower_limit": r.get("lower"), "upper_limit": r.get("upper"), "target": r.get("target"),
                          "importance": r.get("importance") or 1, "noise_sd": fa.get("rmse"),
                          "measurement": "", "source": "user", "status": "accepted"})
        for t in fa.get("terms") or []:
            if t.get("p") is not None and t["p"] <= alpha:
                sign = ""
                if t["kind"] == "main" and t.get("estimate") is not None:
                    sign = " (higher %s %s %s)" % (t["term"], "raises" if t["estimate"] > 0 else "lowers", r["name"])
                what = {"main": "effect of", "interaction": "interaction", "quadratic": "curvature in",
                        "cubic": "curvature in"}.get(t["kind"], "effect of")
                expected.append("%s: %s %s, p = %s%s" % (r["name"], what, t["term"], fmt_p(t["p"]), sign))
        if fa.get("rmse") is not None:
            prior.append("%s: residual noise (RMSE) %s in the analysed experiment." % (r["name"], fmt(fa["rmse"])))
    prior += ["Run note: " + x for x in ctx.get("run_notes") or []]
    prior += list(iv.get("prior_knowledge") or [])
    for rec in recs or []:
        prior.append("Recommended next step: %s. %s" % (rec["title"], rec["why"]))
    st = {
        "schema_version": "1.0", "phase": "review", "turn": 0,
        "project": {"industry": iv.get("industry", ""), "process": iv.get("process", ""),
                    "objective": ctx.get("goal") or iv.get("objective", ""), "stage": "optimization",
                    "budget_runs": None, "run_cost_note": ""},
        "factors": factors, "responses": responses,
        "constraints": {"max_runs": None, "runs_per_day": None,
                        "blocking": {"needed": False, "reason": "", "block_size": None},
                        "disallowed_combinations": [], "linear_constraints": [],
                        "expected_effects": expected, "randomization_restrictions": ""},
        "prior_knowledge": prior, "suggestions": [], "rejected": [],
        "decisions": ["Created by DOE Analyzer from the analysis of '%s'." % (state.get("table") or "")],
        "last_message": "", "last_question": {"text": "", "answer_type": "free_text", "options": []},
        "recommendation": None, "next_suggestion_id": 1,
        "environment": {"jmp_product": "", "jmp_version": "", "model_name": ""},
    }
    return json.dumps({"app": "DOE Interviewer", "schema_version": "1.0", "model_name": "",
                       "state": st, "chat": [], "history": []}, ensure_ascii=False, indent=1)
