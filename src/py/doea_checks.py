"""
doea_checks.py - rule-based checks, independent of the LLM

Two kinds:
- data_checks(design, data): before the first fit, on the table itself
  (missing values, ranges, replicates and pure error, centre points,
  degrees of freedom, mixture sums, unusual values, skewed responses)
- fit_checks(fact, design): on JMP's results of one fit (error df, lack of
  fit, model significance, R2 gap, heredity, residual findings)

Every finding: {"level": "error"|"warning"|"info", "code", "text", "rows": [...],
"response": ""}. Texts name rows and statistics, never measured values, so the
findings can go to the model under the "results" consent. Errors cap the
confidence at low, warnings at medium.
"""

import doea_design as D
from doea_util import _num, fmt, fmt_p

LEVELS = ("error", "warning", "info")


def _f(level, code, text, rows=None, response=""):
    return {"level": level, "code": code, "text": text, "rows": list(rows or []), "response": response}


def _rows_text(rows, limit=8):
    rows = list(rows)
    s = ", ".join(str(r) for r in rows[:limit])
    return s + (" and %d more" % (len(rows) - limit) if len(rows) > limit else "")


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


# ---------------------------------------------------------------------------
# data checks
# ---------------------------------------------------------------------------

def data_checks(design, data, settings=None):
    """-> {"checks": [...], "stats": {...}}"""
    d = design or {}
    data = data or {}
    n = int(d.get("n_rows") or 0)
    excluded = set(d.get("excluded_rows") or [])
    factors = d.get("factors") or []
    responses = d.get("responses") or []
    model = d.get("model") or {}
    out = []
    stats = {"n_rows": n, "n_excluded": len(excluded), "responses": {}}

    if excluded:
        out.append(_f("info", "excluded_rows", "Rows %s are excluded in the table and are left out of the analysis."
                      % _rows_text(sorted(excluded)), sorted(excluded)))
    if not model.get("ok"):
        out.append(_f("warning", "no_model_script",
                      "The table's Model script could not be used (%s). The first fit uses main effects only; "
                      "check the model before you trust the results." % (model.get("error") or "missing")))

    rows = [i for i in range(1, n + 1) if i not in excluded]

    # factor values: missing, outside the coded range
    cont = [f for f in factors if f["role"] in ("Continuous", "Mixture") and f.get("low") is not None]
    for f in factors:
        vals = data.get(f["name"]) or []
        miss = [i for i in rows if i - 1 >= len(vals) or vals[i - 1] in (None, "")]
        if miss:
            out.append(_f("error", "factor_missing", "Factor %s has no setting in rows %s."
                          % (f["name"], _rows_text(miss)), miss))
    for f in cont:
        vals = data.get(f["name"]) or []
        lo, hi = f["low"], f["high"]
        tol = 1e-6 * max(1.0, abs(hi - lo))
        off = [i for i in rows if i - 1 < len(vals) and _num(vals[i - 1]) is not None
               and not (lo - tol <= _num(vals[i - 1]) <= hi + tol)]
        if off:
            out.append(_f("warning", "factor_out_of_range",
                          "Factor %s lies outside its design range (%s to %s) in rows %s: a typing error, or "
                          "a run made at other settings?" % (f["name"], fmt(lo), fmt(hi), _rows_text(off)), off))

    # mixture components must add up to the same total in every run
    mix = [f for f in factors if f["role"] == "Mixture"]
    if len(mix) >= 2:
        sums = []
        for i in rows:
            v = [_num((data.get(f["name"]) or [None] * n)[i - 1]) for f in mix]
            if all(x is not None for x in v):
                sums.append((i, sum(v)))
        if sums:
            total = _median([s for _, s in sums])
            # 0.1 % tolerance: proportions are often entered rounded (1/3 as 0.3333)
            bad = [i for i, s in sums if abs(s - total) > 1e-3 * max(1.0, abs(total))]
            if bad:
                out.append(_f("warning", "mixture_sum", "The mixture components do not add up to %s in rows %s."
                              % (fmt(total), _rows_text(bad)), bad))

    # replicate groups and centre points (on the factor settings)
    def setting(i):
        key = []
        for f in factors:
            v = (data.get(f["name"]) or [None] * n)[i - 1] if i - 1 < len(data.get(f["name"]) or []) else None
            x = _num(v)
            key.append(round(x, 9) if x is not None and f["role"] not in ("Categorical", "Blocking") else str(v))
        return tuple(key)

    centre_rows = []
    if cont:
        for i in rows:
            ok = True
            for f in cont:
                x = _num((data.get(f["name"]) or [None] * n)[i - 1]) if i - 1 < len(data.get(f["name"]) or []) else None
                mid = 0.5 * (f["low"] + f["high"])
                if x is None or abs(x - mid) > 1e-6 * max(1.0, abs(f["high"] - f["low"])):
                    ok = False
                    break
            if ok:
                centre_rows.append(i)
    stats["n_centre"] = len(centre_rows)

    terms = model.get("terms") if model.get("ok") else [{"label": f["name"], "factors": [f["name"]], "attrs": []}
                                                           for f in factors]
    p = D.parameter_count(terms or [], d)
    stats["n_parameters"] = p
    for r in responses:
        vals = data.get(r["name"]) or []
        have = [i for i in rows if i - 1 < len(vals) and _num(vals[i - 1]) is not None]
        miss = [i for i in rows if i not in have]
        rs = {"n_used": len(have), "missing_rows": miss}
        if not have:
            out.append(_f("error", "response_empty", "Response %s has no values yet: enter the results first."
                          % r["name"], [], r["name"]))
            stats["responses"][r["name"]] = rs
            continue
        if miss:
            out.append(_f("warning", "response_missing",
                          "Response %s is missing in rows %s. Was the run lost, or did it fail because of its "
                          "settings? A failed run can be informative." % (r["name"], _rows_text(miss)), miss, r["name"]))
        ys = [_num(vals[i - 1]) for i in have]
        if max(ys) - min(ys) <= 1e-12 * max(1.0, abs(max(ys))):
            out.append(_f("error", "response_constant", "Response %s has the same value in every run; there is "
                          "nothing to model." % r["name"], [], r["name"]))
        # replicates -> pure error
        groups = {}
        for i in have:
            groups.setdefault(setting(i), []).append(i)
        reps = [g for g in groups.values() if len(g) > 1]
        rs["pure_error_df"] = sum(len(g) - 1 for g in reps)
        rs["n_replicate_groups"] = len(reps)
        rs["error_df"] = len(have) - p
        if rs["error_df"] <= 0:
            out.append(_f("error", "no_error_df",
                          "%s: %d runs with values for %d model parameters leave no degrees of freedom for error. "
                          "JMP cannot test the effects; use a smaller model or a screening analysis (Lenth's PSE, "
                          "half-normal plot)." % (r["name"], len(have), p), [], r["name"]))
        elif rs["error_df"] < 3:
            out.append(_f("warning", "few_error_df",
                          "%s: only %d degrees of freedom for error (%d runs, %d parameters). Tests have little "
                          "power; p-values are unstable." % (r["name"], rs["error_df"], len(have), p), [], r["name"]))
        if rs["pure_error_df"] == 0:
            out.append(_f("info", "no_pure_error", "%s: no replicated runs, so JMP cannot test lack of fit."
                          % r["name"], [], r["name"]))
        # unusual values (robust z), before any model: only a prompt to check the runs
        if len(ys) >= 6:
            med = _median(ys)
            mad = _median([abs(y - med) for y in ys])
            if mad > 0:
                far = [i for i, y in zip(have, ys) if abs(y - med) / (1.4826 * mad) > 3.5]
                if far:
                    out.append(_f("info", "unusual_value",
                                  "%s: rows %s are far from the other runs. Check the records; the residuals after "
                                  "the first fit tell whether the model explains them." % (r["name"], _rows_text(far)),
                                  far, r["name"]))
            pos = [y for y in ys if y > 0]
            if len(pos) == len(ys) and min(ys) > 0 and max(ys) / min(ys) > 10:
                out.append(_f("info", "skewed_response",
                              "%s spans more than a factor of 10. A log transformation (Box-Cox in JMP) may fit "
                              "better." % r["name"], [], r["name"]))
        if not r.get("has_limits"):
            out.append(_f("info", "no_response_limits",
                          "%s has no Response Limits (goal, limits). The optimization step needs them; JMP Pro's "
                          "Bayesian Optimization requires them." % r["name"], [], r["name"]))
        stats["responses"][r["name"]] = rs

    if d.get("whole_plot"):
        wp = data.get(d["whole_plot"]) or []
        n_wp = len(set(str(wp[i - 1]) for i in rows if i - 1 < len(wp)))
        stats["n_whole_plots"] = n_wp
        out.append(_f("info", "split_plot",
                      "Split-plot design: %d whole plots (column %s). Effects of hard-to-change factors are tested "
                      "against the whole-plot variation (REML), with fewer degrees of freedom."
                      % (n_wp, d["whole_plot"])))
    if centre_rows:
        out.append(_f("info", "centre_points", "%d centre point run(s): rows %s."
                      % (len(centre_rows), _rows_text(centre_rows)), centre_rows))
    out.append(_f("info", "run_order", "The row order is taken as the run order (JMP writes designs in run order). "
                  "If the table was sorted, tell me."))
    for note in d.get("notes") or []:
        out.append(_f("info", "table_note", note))
    return {"checks": out, "stats": stats}


# ---------------------------------------------------------------------------
# checks on one fit (JMP's results, see doea_facts)
# ---------------------------------------------------------------------------

def fit_checks(fact, design, settings=None, expected_sd=None):
    """expected_sd: the noise standard deviation expected before the experiment
    (DOE Interviewer's noise_sd), compared with JMP's RMSE."""
    alpha = float((settings or {}).get("alpha") or 0.05)
    r = fact.get("response", "")
    out = []
    edf = fact.get("error_df")
    if edf is not None and edf <= 0:
        out.append(_f("error", "no_error_df", "%s: the fit has no degrees of freedom for error; effects cannot be "
                      "tested." % r, [], r))
    elif edf is not None and edf < 3:
        out.append(_f("warning", "few_error_df", "%s: only %s error degrees of freedom." % (r, fmt(edf)), [], r))
    mp = fact.get("model_p")
    if mp is not None and mp > alpha:
        out.append(_f("warning", "model_not_significant",
                      "%s: the model as a whole is not significant (p = %s). The factors may not matter in the "
                      "tested ranges, or the noise is large." % (r, fmt_p(mp)), [], r))
    lof = fact.get("lof_p")
    if lof is not None and lof < alpha:
        out.append(_f("warning", "lack_of_fit",
                      "%s: significant lack of fit (p = %s): the model misses something, often curvature or an "
                      "interaction. Predictions are not reliable yet." % (r, fmt_p(lof)), [], r))
    if fact.get("pure_error_df") in (None, 0) and fact.get("lof_p") is None and edf:
        out.append(_f("info", "no_lof_test", "%s: no lack-of-fit test (no replicated runs)." % r, [], r))
    rsq, adj = fact.get("rsq"), fact.get("rsq_adj")
    if rsq is not None and adj is not None and rsq - adj > 0.10:
        out.append(_f("info", "rsq_gap", "%s: RSquare %s against RSquare Adj %s: the model carries terms that add "
                      "little." % (r, fmt(rsq, 3), fmt(adj, 3)), [], r))
    if rsq is not None and rsq < 0.5 and (mp is None or mp <= alpha):
        out.append(_f("warning", "low_rsq", "%s: RSquare %s: most of the variation is not explained. Predictions "
                      "will be uncertain." % (r, fmt(rsq, 3)), [], r))
    rmse = fact.get("rmse")
    if expected_sd and rmse is not None:
        if rmse > 2 * expected_sd:
            out.append(_f("warning", "noise_larger", "%s: the residual noise (RMSE %s) is more than twice what was "
                          "expected before the experiment (%s). Was the process or the measurement less stable "
                          "than planned?" % (r, fmt(rmse), fmt(expected_sd)), [], r))
        elif rmse < 0.5 * expected_sd:
            out.append(_f("info", "noise_smaller", "%s: the residual noise (RMSE %s) is below half of what was "
                          "expected (%s); effects are easier to see than planned." % (r, fmt(rmse), fmt(expected_sd)),
                          [], r))
    terms = fact.get("model_terms") or []
    for t, missing in D.heredity_violations(terms):
        out.append(_f("warning", "heredity", "%s: %s is in the model without %s (effect heredity)."
                      % (r, t, missing), [], r))
    if any(f["role"] == "Mixture" for f in (design or {}).get("factors") or []):
        out.append(_f("info", "mixture_coefficients",
                      "%s: mixture model. Its coefficients are blending properties of the pure components, not "
                      "effects; compare components with the Profiler or a trace plot." % r, [], r))
    # residual findings (filled in by the report reader once residuals are read)
    big = [x for x in fact.get("studentized") or [] if x.get("value") is not None and abs(x["value"]) > 3]
    if big:
        rows = [x["row"] for x in big]
        out.append(_f("warning", "outlier", "%s: rows %s have studentized residuals beyond 3. Check these runs "
                      "before you trust the model." % (r, _rows_text(rows)), rows, r))
    dw = fact.get("durbin_watson_p")
    if dw is not None and dw < alpha:
        out.append(_f("warning", "run_order_trend", "%s: the residuals depend on the run order (Durbin-Watson p = %s): "
                      "a drift or a time effect during the experiment?" % (r, fmt_p(dw)), [], r))
    return out


def confidence(checks):
    """'high' | 'medium' | 'low' from the findings, and the reason."""
    errs = [c for c in checks if c["level"] == "error"]
    warns = [c for c in checks if c["level"] == "warning"]
    if errs:
        return "low", "; ".join(c["text"] for c in errs[:2])
    if warns:
        return "medium", "; ".join(c["text"] for c in warns[:2])
    return "high", "No rule-based check found a problem."


def count(checks):
    return {lv: sum(1 for c in checks if c["level"] == lv) for lv in LEVELS}

