"""
doea_facts.py - JMP's report tables -> a fact sheet with IDs

JSL reads the report of a fit into a plain structure (doea report reader):

  {"platform": "Fit Least Squares",
   "outlines": [{"path": ["Response Yield", "Summary of Fit"], "title": "Summary of Fit",
                 "help_key": "...",
                 "tables": [{"columns": [{"heading": "...", "kind": "string"|"number",
                                          "values": [...]}]}]}]}

This module finds the standard tables by title (English JMP first; help keys
are added once the probe shows them), and builds one fact sheet per response:

  {"id": "F1", "response": "Yield", "platform", "n", "rsq", "rsq_adj", "rmse",
   "mean", "model_df", "error_df", "model_p", "lof_p", "lof_df", "pure_error_df",
   "max_rsq", "terms": [{"id": "F1.T1", "term": "Temp", "estimate", "se", "t", "p",
   "effect", "coded", "kind"}], "model_terms": [...], "unmatched": [...]}

Every number the LLM may quote has a reference such as F1.rsq or F1.T3.p.
"""

import re

from doea_util import _num, _s, fmt, fmt_p

# outline titles (normalised) of the tables the add-in reads
TITLES = {
    "summary_of_fit": ["summaryoffit"],
    "anova": ["analysisofvariance"],
    "lack_of_fit": ["lackoffit"],
    "parameter_estimates": ["parameterestimates", "sortedparameterestimates"],
    "effect_tests": ["effecttests", "fixedeffecttests"],
    "effect_summary": ["effectsummary"],
}


def _h(text):
    """Normalised heading / label: 'Prob>|t|' -> 'probt', 'RSquare Adj' -> 'rsquareadj'."""
    return re.sub(r"[^a-z0-9]", "", _s(text).lower())


def _kind_of(title):
    k = _h(title)
    for key, names in TITLES.items():
        if k in names:
            return key
    return ""


def _table_cols(table):
    """{normalised heading: column} plus the list in order."""
    cols = table.get("columns") or []
    return {_h(c.get("heading")): c for c in cols}, cols


def _first_string_col(cols):
    for c in cols:
        if c.get("kind") == "string":
            return c
    return None


def _num_by_heading(colmap, *names):
    for n in names:
        if n in colmap:
            return colmap[n]
    return None


def _vals(col):
    return [_num(v) for v in (col or {}).get("values") or []]


def _rows_by_label(table, label_heading_names=("source", "term", "")):
    """{normalised label: {normalised heading: number}} for a table whose first
    string column labels the rows (ANOVA, Lack of Fit, Summary of Fit)."""
    colmap, cols = _table_cols(table)
    lab = None
    for n in label_heading_names:
        if n in colmap and colmap[n].get("kind") == "string":
            lab = colmap[n]
            break
    lab = lab or _first_string_col(cols)
    if lab is None:
        return {}
    out = {}
    for i, label in enumerate(lab.get("values") or []):
        row = {}
        for c in cols:
            if c is lab or c.get("kind") != "number":
                continue
            v = (c.get("values") or [None] * (i + 1))
            row[_h(c.get("heading")) or "value"] = _num(v[i]) if i < len(v) else None
        out[_h(label)] = row
    return out


def _response_of(path):
    """'Response Yield' -> 'Yield' (Fit Least Squares names one outline per response)."""
    for p in path or []:
        m = re.match(r"^\s*Response\s+(.+?)\s*$", _s(p))
        if m:
            return m.group(1)
    return ""


def split_by_response(extraction, responses):
    """{response: [outline, ...]} - outlines are assigned by the 'Response X'
    outline above them; with one response everything belongs to it."""
    out = {r: [] for r in responses}
    for ob in extraction.get("outlines") or []:
        r = _response_of(ob.get("path"))
        if r in out:
            out[r].append(ob)
        elif len(responses) == 1:
            out[responses[0]].append(ob)
    return out


# ---------------------------------------------------------------------------
# term labels in reports
# ---------------------------------------------------------------------------

_CODED = re.compile(r"\(\s*[-+]?[\d.eE+-]+\s*,\s*[-+]?[\d.eE+-]+\s*\)")
_CENTRED = re.compile(r"\(\s*([^()]+?)\s*-\s*[-+]?[\d.eE+-]+\s*\)")
_LEVEL = re.compile(r"\[[^\[\]]*\]")


def parse_label(label):
    """Report term label -> (sorted factor names, coded?, level text).
    'Temp(60,90)' -> (['Temp'], True, ''); '(Temp-75)*(Time-5)' -> (['Temp','Time'], False, '');
    'Supplier[A]' -> (['Supplier'], False, 'A'); 'Temp*Temp' -> (['Temp','Temp'], False, '')."""
    s = _s(label)
    coded = bool(_CODED.search(s))
    s = _CODED.sub("", s)
    s = _CENTRED.sub(lambda m: m.group(1), s)
    levels = _LEVEL.findall(s)
    s = _LEVEL.sub("", s)
    parts = [p.strip() for p in s.split("*") if p.strip()]
    return sorted(parts), coded, ",".join(x.strip("[]") for x in levels)


def match_term(label, terms):
    """The model term (dict) a report label belongs to, or None."""
    fs, _, _ = parse_label(label)
    for t in terms:
        if sorted(t["factors"]) == fs:
            return t
    # labels shown without spaces / with different case
    key = [re.sub(r"\s+", "", f).lower() for f in fs]
    for t in terms:
        if sorted(re.sub(r"\s+", "", f).lower() for f in t["factors"]) == sorted(key):
            return t
    return None


def term_kind(term):
    fs = term["factors"]
    if term.get("nested"):
        return "nested"
    if any(a.lower() == "random" for a in term.get("attrs") or []):
        return "random"
    if len(fs) == 1:
        return "main"
    if len(set(fs)) == 1:
        return "quadratic" if len(fs) == 2 else "cubic"
    return "interaction"


# ---------------------------------------------------------------------------
# fact sheet
# ---------------------------------------------------------------------------

def build_fact(fit_id, response, outlines, terms, design, platform="Fit Least Squares"):
    fact = {"id": fit_id, "response": response, "platform": platform, "n": None, "rsq": None, "rsq_adj": None,
            "rmse": None, "mean": None, "model_df": None, "error_df": None, "model_p": None, "lof_p": None,
            "lof_df": None, "pure_error_df": None, "max_rsq": None, "terms": [], "model_terms": list(terms),
            "unmatched": [], "tables_found": []}
    factors = {f["name"]: f for f in (design or {}).get("factors") or []}
    per_term = {t["label"]: {"term": t["label"], "kind": term_kind(t), "estimate": None, "se": None, "t": None,
                             "p": None, "effect_p": None, "effect": None, "coded": 0, "levels": []}
                for t in terms}
    for ob in outlines:
        kind = _kind_of(ob.get("title"))
        if not kind:
            continue
        fact["tables_found"].append(kind)
        for table in ob.get("tables") or []:
            if kind == "summary_of_fit":
                rows = _rows_by_label(table)
                g = lambda *ks: next((list(rows[k].values())[0] for k in ks if k in rows and rows[k]), None)  # noqa
                fact["rsq"] = g("rsquare")
                fact["rsq_adj"] = g("rsquareadj")
                fact["rmse"] = g("rootmeansquareerror")
                fact["mean"] = g("meanofresponse")
                n = g("observationsorsumwgts", "observations")
                fact["n"] = int(n) if n is not None else None
            elif kind == "anova":
                rows = _rows_by_label(table)
                m, e = rows.get("model", {}), rows.get("error", {})
                fact["model_df"] = m.get("df")
                fact["error_df"] = e.get("df")
                fact["model_p"] = m.get("probf") if m.get("probf") is not None else m.get("probgtf")
            elif kind == "lack_of_fit":
                rows = _rows_by_label(table)
                lof, pe = rows.get("lackoffit", {}), rows.get("pureerror", {})
                fact["lof_p"] = lof.get("probf")
                fact["lof_df"] = lof.get("df")
                fact["pure_error_df"] = pe.get("df")
                # JMP prints Max RSq in the right column of this table; take it from whichever row holds it
                fact["max_rsq"] = next((row.get("maxrsq") for row in rows.values() if row.get("maxrsq") is not None), None)
            elif kind == "parameter_estimates":
                colmap, cols = _table_cols(table)
                lab = colmap.get("term") or _first_string_col(cols)
                est = _vals(_num_by_heading(colmap, "estimate"))
                se = _vals(_num_by_heading(colmap, "stderror"))
                tr = _vals(_num_by_heading(colmap, "tratio"))
                pv = _vals(_num_by_heading(colmap, "probt", "prob"))
                for i, label in enumerate((lab or {}).get("values") or []):
                    if _h(label) == "intercept":
                        fact["intercept"] = {"estimate": est[i] if i < len(est) else None,
                                             "p": pv[i] if i < len(pv) else None}
                        continue
                    t = match_term(label, terms)
                    if t is None:
                        fact["unmatched"].append(_s(label))
                        continue
                    _, coded, level = parse_label(label)
                    pt = per_term[t["label"]]
                    if level:
                        pt["levels"].append({"level": level, "estimate": est[i] if i < len(est) else None,
                                             "p": pv[i] if i < len(pv) else None})
                        continue
                    pt["estimate"] = est[i] if i < len(est) else None
                    pt["se"] = se[i] if i < len(se) else None
                    pt["t"] = tr[i] if i < len(tr) else None
                    pt["p"] = pv[i] if i < len(pv) else None
                    pt["coded"] = 1 if coded else 0
            elif kind in ("effect_tests", "effect_summary"):
                colmap, cols = _table_cols(table)
                lab = colmap.get("source") or _first_string_col(cols)
                pv = _vals(_num_by_heading(colmap, "probf", "pvalue", "prob"))
                for i, label in enumerate((lab or {}).get("values") or []):
                    t = match_term(label, terms)
                    if t is None:
                        if _h(label) not in ("intercept",):
                            fact["unmatched"].append(_s(label))
                        continue
                    if i < len(pv) and pv[i] is not None and (kind == "effect_tests" or
                                                              per_term[t["label"]]["effect_p"] is None):
                        per_term[t["label"]]["effect_p"] = pv[i]
    # one p-value per term: the effect test (all levels of a categorical term),
    # else the parameter estimate
    for k, t in enumerate(terms, start=1):
        pt = per_term[t["label"]]
        pt["id"] = "%s.T%d" % (fit_id, k)
        if pt["effect_p"] is not None:
            pt["p"] = pt["effect_p"]
        f = factors.get(t["factors"][0]) if len(t["factors"]) == 1 else None
        if pt["kind"] == "main" and f and pt["estimate"] is not None and f["role"] in ("Continuous", "Discrete Numeric"):
            if pt["coded"]:
                pt["effect"] = 2.0 * pt["estimate"]
            elif f.get("low") is not None and f.get("high") is not None:
                pt["effect"] = pt["estimate"] * (f["high"] - f["low"])
        fact["terms"].append(pt)
    fact["unmatched"] = sorted(set(fact["unmatched"]))
    return fact


def build_facts(extraction, fit_id_start, model_terms_by_response, design):
    """Fact sheets for every response of one fit. model_terms_by_response:
    {response: [terms]}. Fit ids: F<n>, F<n+1>, ..."""
    responses = list(model_terms_by_response.keys())
    parts = split_by_response(extraction or {}, responses)
    facts, k = [], int(fit_id_start)
    for r in responses:
        facts.append(build_fact("F%d" % k, r, parts.get(r) or [], model_terms_by_response[r], design,
                                (extraction or {}).get("platform") or "Fit Least Squares"))
        k += 1
    return facts


# ---------------------------------------------------------------------------
# references
# ---------------------------------------------------------------------------

FIT_FIELDS = ["n", "rsq", "rsq_adj", "rmse", "mean", "model_df", "error_df", "model_p", "lof_p", "lof_df",
              "pure_error_df", "max_rsq"]
TERM_FIELDS = ["estimate", "se", "t", "p", "effect"]
P_FIELDS = {"model_p", "lof_p", "p"}


def index(facts):
    """{reference: number} of every number in the fact sheets."""
    out = {}
    for f in facts or []:
        for k in FIT_FIELDS:
            if f.get(k) is not None:
                out["%s.%s" % (f["id"], k)] = f[k]
        for t in f.get("terms") or []:
            for k in TERM_FIELDS:
                if t.get(k) is not None:
                    out["%s.%s" % (t["id"], k)] = t[k]
    return out


def format_ref(ref, v):
    field = ref.rsplit(".", 1)[-1]
    if field in P_FIELDS:
        return fmt_p(v)
    if field in ("rsq", "rsq_adj", "max_rsq"):
        return fmt(v, 3)
    return fmt(v)


def for_model(facts, alpha=0.05):
    """Compact fact sheets as the model sees them (values formatted like JMP)."""
    out = []
    for f in facts or []:
        d = {"id": f["id"], "response": f["response"], "platform": f["platform"]}
        for k in FIT_FIELDS:
            if f.get(k) is not None:
                d[k] = format_ref("x." + k, f[k])
        d["terms"] = []
        for t in f.get("terms") or []:
            e = {"id": t["id"], "term": t["term"], "kind": t["kind"]}
            for k in TERM_FIELDS:
                if t.get(k) is not None:
                    e[k] = format_ref("x." + k, t[k])
            if t.get("p") is not None:
                e["active"] = t["p"] <= alpha
            if t.get("levels"):
                e["levels"] = [{"level": x["level"], "estimate": fmt(x["estimate"])} for x in t["levels"]]
            d["terms"].append(e)
        out.append(d)
    return out
