"""
doea_design.py - the DOE table: factors, responses, scripts, the planned model

JSL describes the user's table (columns, properties as text, values as JSON,
the table's own script from Get Script). This module turns that description
into the design the analysis works with:

  design = {
    "table", "n_rows", "design_type",
    "factors":   [{name, role, low, high, levels, coding, changes, units, notes}],
    "responses": [{name, goal, lower, upper, target, importance, units}],
    "whole_plot", "pattern", "other_columns",
    "script_names", "scripts": {name: JSL text},
    "model": planned model from the Model script (see parse_fit_model),
    "excluded_rows": [1-based row numbers],
    "notes": [what could not be read],
  }
  data = {column name: [values]}  (kept apart; measured values never go to the
                                   model without consent)

Model terms are dicts {label, factors, attrs, nested, src}; label is the name
JMP shows in reports (Temp, Temp*Time, Temp*Temp, B[A]).
"""

import json
import re

import doea_jsl as J
from doea_util import _s, _num, _enum, _key, loads

FACTOR_ROLES = ["Continuous", "Discrete Numeric", "Categorical", "Mixture", "Blocking", "Covariate",
                "Uncontrolled", "Constant", "Signal"]
GOALS = ["Maximize", "Minimize", "Match Target", "None"]

# design families from the DOE Dialog script: DOE( <platform>, {...} )
DESIGN_TYPES = {
    "customdesign": "Custom Design",
    "definitivescreeningdesign": "Definitive Screening Design",
    "definitivescreening": "Definitive Screening Design",
    "screeningdesign": "Screening Design",
    "responsesurfacedesign": "Response Surface Design",
    "fullfactorialdesign": "Full Factorial Design",
    "mixturedesign": "Mixture Design",
    "spacefillingdesign": "Space Filling Design",
    "augmentdesign": "Augment Design",
    "taguchiarrays": "Taguchi Arrays",
}


# ---------------------------------------------------------------------------
# table description from JSL
# ---------------------------------------------------------------------------

def _values(col):
    """Column values from JSL: values_kind 'json' (numbers, locale-independent),
    'list' (JSON array of strings) or 'matrix' (Char() of a matrix, fallback)."""
    if "values" in col:
        return col["values"]
    txt = _s(col.get("values_text"))
    kind = col.get("values_kind")
    if kind in ("json", "list"):
        raw = loads(txt, [])
        flat, stack = [], [raw]
        while stack:
            x = stack.pop(0)
            if isinstance(x, list):
                stack = list(x) + stack
            else:
                flat.append(x)
        if kind == "json":
            return [None if (x is None or x == "" or (isinstance(x, float) and x != x)) else _num(x) for x in flat]
        return [_s(x) for x in flat]
    inner = txt.strip().lstrip("[").rstrip("]")
    toks = [t for t in re.split(r"[,\s]+", inner) if t != ""]
    return [None if t == "." else _num(t) for t in toks]


def _prop(text, name):
    """Value inside name(...) of a property text, e.g. Goal( Maximize )."""
    m = re.search(r"\b%s\s*\(\s*([^()]*?)\s*\)" % re.escape(name), _s(text), flags=re.I)
    return m.group(1).strip().strip('"') if m else ""


_SCRIPT_PROPS = {
    "design_role": r'Set Property\(\s*"Design Role"\s*,\s*(Design Role\(\s*[^()]*?\s*\))',
    "factor_changes": r'Set Property\(\s*"Factor Changes"\s*,\s*([A-Za-z][A-Za-z ]*?)\s*\)',
    "coding": r'Set Property\(\s*"Coding"\s*,\s*(\{[^{}]*\})',
    "response_limits": r'Set Property\(\s*"Response Limits"\s*,\s*(\{(?:[^{}]|\{[^{}]*\})*\})',
    "notes": r'Set Property\(\s*"Notes"\s*,\s*"((?:[^"\\]|\\.)*)"',
    "mixture": r'Set Property\(\s*"Mixture"\s*,\s*(Mixture\([^()]*\))',
}


def _props_from_script(col):
    """Fill properties that came back empty from the column's script text."""
    txt = _s(col.get("script"))
    if not txt:
        return col
    for key, pat in _SCRIPT_PROPS.items():
        if _s(col.get(key)):
            continue
        m = re.search(pat, txt)
        if m:
            col[key] = m.group(1)
    return col


def _role(col):
    txt = _s(col.get("design_role"))
    if not txt:
        return ""
    return _enum(_prop(txt, "Design Role") or txt, FACTOR_ROLES, "")


def _units(col):
    m = re.search(r"Units:\s*([^\s;,]+)", _s(col.get("notes")))
    return m.group(1) if m else _s(col.get("units"))


def _coding(col):
    nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", _s(col.get("coding")))
    return [float(nums[0]), float(nums[1])] if len(nums) >= 2 else None


def _factor(col, values):
    role = _role(col)
    f = {"name": col["name"], "role": role, "changes": "Easy", "units": _units(col),
         "notes": re.sub(r"Units:\s*[^\s;,]+[;,]?\s*", "", _s(col.get("notes"))).strip(),
         "low": None, "high": None, "levels": [], "coding": _coding(col)}
    ch = _s(col.get("factor_changes")).lower()
    f["changes"] = "Very Hard" if "very" in ch else ("Hard" if "hard" in ch else "Easy")
    present = [v for v in values if v not in (None, "")]
    if role in ("Categorical", "Blocking") or _s(col.get("data_type")).lower().startswith("char"):
        seen = []
        for v in present:
            if _s(v) not in seen:
                seen.append(_s(v))
        f["levels"] = seen
    else:
        nums = [x for x in (_num(v) for v in present) if x is not None]
        if role == "Discrete Numeric":
            f["levels"] = sorted(set(nums))
        if f["coding"]:
            f["low"], f["high"] = f["coding"]
        elif nums:
            f["low"], f["high"] = min(nums), max(nums)
    return f


def _response(col):
    txt = _s(col.get("response_limits"))
    r = {"name": col["name"], "goal": _enum(_prop(txt, "Goal"), GOALS, "") if txt else "",
         "lower": _num(_prop(txt, "Lower")), "upper": _num(_prop(txt, "Upper")),
         "target": None, "importance": _num(_prop(txt, "Importance")), "units": _units(col),
         "has_limits": 1 if txt else 0}
    if r["goal"] == "Match Target":
        r["target"] = _num(_prop(txt, "Middle"))
    return r


# ---------------------------------------------------------------------------
# table scripts
# ---------------------------------------------------------------------------

def table_scripts(table_script):
    """{name: JSL text} of the New Script( "name", ... ) parts of a table's
    Get Script text. Returns ({}, error) when the text cannot be read."""
    if not _s(table_script):
        return {}, ""
    try:
        nodes = J.parse(table_script)
    except J.JslError as e:
        return _scripts_by_regex(table_script), "table script read in fallback mode (%s)" % e
    out = {}
    for c in J.find_calls(nodes, "New Script"):
        a = c["args"]
        if len(a) >= 2 and a[0].get("t") == "str":
            out[a[0]["v"]] = a[1]["src"] if len(a) == 2 else ", ".join(x["src"] for x in a[1:])
    return out, ""


def _scripts_by_regex(text):
    """Fallback: script bodies found by bracket counting after New Script( "name","""
    out = {}
    for m in re.finditer(r'New Script\(\s*"((?:[^"\\]|\\!.)*)"\s*,', text):
        i, depth, q = m.end(), 1, False
        j = i
        while j < len(text) and depth:
            ch = text[j]
            if q:
                if text.startswith("\\!", j):
                    j += 3
                    continue
                if ch == '"':
                    q = False
            elif ch == '"':
                q = True
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            j += 1
        out[m.group(1)] = text[i:j - 1].strip()
    return out


def design_type(scripts, table_vars):
    """Design family from the DOE Dialog script (DOE( Custom Design, ... ))."""
    for name in ("DOE Dialog", "DOE Script"):
        txt = scripts.get(name, "")
        if txt:
            try:
                node = J.parse_one(txt)
                for c in J.find_calls(node, "DOE"):
                    if c["args"] and c["args"][0].get("t") == "name":
                        key = re.sub(r"\s+", "", c["args"][0]["name"]).lower()
                        return DESIGN_TYPES.get(key, c["args"][0]["name"])
            except J.JslError:
                m = re.match(r"\s*DOE\(\s*([A-Za-z ]+?)\s*,", txt)
                if m:
                    return DESIGN_TYPES.get(re.sub(r"\s+", "", m.group(1)).lower(), m.group(1))
    for k, v in (table_vars or {}).items():
        if _key(k) in ("design", "design type"):
            return _s(v)
    if "Fit Definitive Screening" in scripts:
        return "Definitive Screening Design"
    return ""


# ---------------------------------------------------------------------------
# the planned model (Fit Model script)
# ---------------------------------------------------------------------------

def _term(node):
    """Effect node -> term dict, or None for anything that is not a model effect."""
    attrs, nested = [], []
    n = node
    # attributes: :A & RS & Mixture, :Whole Plots & Random
    while n.get("t") == "op" and n["op"] == "&":
        b = n["b"]
        if b.get("t") == "name":
            attrs.insert(0, b["name"])
        elif b.get("t") == "call":
            attrs.insert(0, b["name"])
        n = n["a"]
    factors = []

    def collect(x):
        if x.get("t") == "col":
            factors.append(x["name"])
            return True
        if x.get("t") == "op" and x["op"] == "*":
            return collect(x["a"]) and collect(x["b"])
        if x.get("t") == "sub":
            ok = collect(x["a"])
            for ix in x["index"]:
                if ix.get("t") == "col":
                    nested.append(ix["name"])
                else:
                    return False
            return ok
        return False

    if not collect(n) or not factors:
        return None
    label = "*".join(factors) + ("[" + ",".join(nested) + "]" if nested else "")
    return {"label": label, "factors": factors, "attrs": attrs, "nested": nested, "src": node["src"]}


def parse_fit_model(text):
    """Fit Model script -> {"ok", "error", "y", "terms", "personality", "emphasis",
    "no_intercept", "has_run", "options": [JSL text of other arguments]}."""
    out = {"ok": 0, "error": "", "y": [], "terms": [], "personality": "", "emphasis": "",
           "no_intercept": 0, "has_run": 0, "options": [], "unread": []}
    if not _s(text):
        out["error"] = "no Model script"
        return out
    try:
        nodes = J.parse(text)
    except J.JslError as e:
        out["error"] = "could not read the Model script: %s" % e
        return out
    calls = J.find_calls(nodes, "Fit Model")
    if not calls:
        out["error"] = "the Model script has no Fit Model( ... )"
        return out
    fm = calls[0]
    for a in fm["args"]:
        nm = J._norm(a.get("name")) if a.get("t") in ("call", "name") else ""
        if nm == "y" and a.get("t") == "call":
            out["y"] = [x["name"] for x in a["args"] if x.get("t") == "col"]
        elif nm == "effects" and a.get("t") == "call":
            for e in a["args"]:
                t = _term(e)
                if t:
                    out["terms"].append(t)
                else:
                    out["unread"].append(e["src"])
        elif nm == "personality":
            out["personality"] = _s(J.value(a["args"][0])) if a.get("args") else ""
            out["options"].append(a["src"])
        elif nm == "emphasis":
            out["emphasis"] = _s(J.value(a["args"][0])) if a.get("args") else ""
            out["options"].append(a["src"])
        elif nm == "nointercept":
            v = J.value(a["args"][0]) if a.get("args") else 1
            out["no_intercept"] = 1 if v in (1, 1.0, None) else 0
            out["options"].append(a["src"])
        elif nm in ("run", "runmodel"):
            out["has_run"] = 1
        else:
            out["options"].append(a["src"])
    out["ok"] = 1 if out["y"] and out["terms"] and not out["unread"] else 0
    if out["unread"]:
        # never rewrite a model the add-in does not fully understand
        out["error"] = "effects the add-in cannot read: " + ", ".join(out["unread"])
    if not out["ok"] and not out["error"]:
        out["error"] = "the Model script names no response (Y) or no effects"
    return out


def model_from_info(info, scripts):
    """The planned model: the table's Model script (Get Property, else from the
    table script)."""
    txt = _s(info.get("model_script")) or scripts.get("Model", "") or scripts.get("model", "")
    m = parse_fit_model(txt)
    m["script"] = txt
    return m


# ---------------------------------------------------------------------------
# reading the whole table
# ---------------------------------------------------------------------------

def read_design(info_json):
    """Table description (JSON from JSL) -> {"ok", "error", "design", "data"}."""
    info = loads(info_json, {})
    cols = info.get("columns") or []
    if not cols:
        return {"ok": 0, "error": "the table has no columns", "design": None, "data": {}}
    data, by_name = {}, {}
    for c in cols:
        c = _props_from_script(dict(c))
        c["name"] = _s(c.get("name"))
        by_name[c["name"]] = c
        data[c["name"]] = _values(c)
    scripts, script_note = table_scripts(info.get("table_script"))
    for k, v in (info.get("scripts") or {}).items():      # scripts read one by one (Get Property)
        scripts.setdefault(_s(k), _s(v))
    model = model_from_info(info, scripts)
    notes = [script_note] if script_note else []

    random_cols = set()
    for t in model["terms"]:
        if any(a.lower() == "random" for a in t["attrs"]):
            random_cols.update(t["factors"])

    factors, responses, other = [], [], []
    y_names = set(model["y"])
    for c in cols:
        name = c["name"]
        cc = by_name[name]
        if name in random_cols:
            continue
        if _role(cc):
            factors.append(_factor(cc, data[name]))
        elif _s(cc.get("response_limits")) or name in y_names:
            responses.append(_response(cc))
        else:
            other.append(name)
    # factors named in the model but without Design Role (older tables)
    in_model = []
    for t in model["terms"]:
        for f in t["factors"]:
            if f not in in_model and f not in random_cols:
                in_model.append(f)
    known = {f["name"] for f in factors}
    for name in in_model:
        if name not in known and name in by_name:
            cc = dict(by_name[name])
            cc["design_role"] = "Categorical" if _s(cc.get("data_type")).lower().startswith("char") else "Continuous"
            factors.append(_factor(cc, data[name]))
            notes.append("'%s' is in the Model script but has no Design Role; treated as %s"
                         % (name, factors[-1]["role"].lower()))
            if name in other:
                other.remove(name)
    if model["ok"]:
        missing = [y for y in model["y"] if y not in by_name]
        if missing:
            notes.append("Model script names responses that are not in the table: " + ", ".join(missing))
    whole_plot = sorted(random_cols)[0] if random_cols else ""
    pattern = next((n for n in other if _key(n) == "pattern"), "")
    # JSL sends As List( matrix ): a column matrix can arrive as nested lists
    ex_flat, stack = [], [info.get("excluded_rows") or []]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(x)
        elif _num(x) is not None:
            ex_flat.append(int(_num(x)))
    excluded = sorted(set(ex_flat))
    design = {
        "table": _s(info.get("table")),
        "n_rows": int(_num(info.get("n_rows")) or 0),
        "design_type": design_type(scripts, info.get("table_vars") or {}),
        "factors": factors,
        "responses": responses,
        "whole_plot": whole_plot,
        "pattern": pattern,
        "other_columns": [n for n in other if n != pattern],
        "script_names": sorted(scripts.keys()),
        "scripts": scripts,
        "model": {k: v for k, v in model.items()},
        "excluded_rows": excluded,
        "table_vars": {_s(k): _s(v) for k, v in (info.get("table_vars") or {}).items()},
        "notes": notes,
    }
    if not factors:
        return {"ok": 0, "error": "No factors found: this does not look like a table made by a JMP DOE "
                                  "platform (no column has a Design Role).", "design": design, "data": data}
    if not responses:
        # a response column added by hand has no Response Limits: take numeric
        # columns without a design role that hold values
        skip = {_key(x) for x in ("pattern", "run", "run order", "whole plots", "subplots", "block")}
        for name in list(design["other_columns"]):
            cc = by_name[name]
            vals = [v for v in data.get(name) or [] if _num(v) is not None]
            if _key(name) in skip or _s(cc.get("data_type")).lower().startswith("char") or not vals:
                continue
            responses.append(_response(cc))
            design["other_columns"].remove(name)
        if responses:
            notes.append("No column has Response Limits; taken as responses: %s. Set Response Limits (goal, "
                         "limits) in JMP for the optimization step." % ", ".join(r["name"] for r in responses))
    if not responses:
        return {"ok": 0, "error": "No responses found: no column has Response Limits, the Model script names no "
                                  "response, and no other numeric column holds values.", "design": design,
                "data": data}
    return {"ok": 1, "error": "", "design": design, "data": data}


# ---------------------------------------------------------------------------
# model terms: heredity, parameters
# ---------------------------------------------------------------------------

def _ms(term):
    return sorted(term["factors"])


def contains(big, small):
    """True if term `small` is part of term `big` (as a sub-multiset of factors)."""
    b, s = list(_ms(big)), _ms(small)
    if len(s) >= len(b):
        return False
    for f in s:
        if f in b:
            b.remove(f)
        else:
            return False
    return True


def is_random(term):
    return any(a.lower() == "random" for a in term.get("attrs") or [])


def is_mixture_main(term, design):
    mix = {f["name"] for f in design.get("factors") or [] if f["role"] == "Mixture"}
    return len(term["factors"]) == 1 and term["factors"][0] in mix


def heredity_parents(term, terms):
    """Terms in the model that `term` contains (its lower-order parents)."""
    return [t for t in terms if contains(term, t)]


def heredity_violations(terms):
    """(term, missing parent label) pairs for strong heredity."""
    labels = {"*".join(_ms(t)) for t in terms}
    out = []
    for t in terms:
        fs = _ms(t)
        if len(fs) < 2 or t.get("nested"):
            continue
        # every lower-order sub-term must be in the model
        subs = set()
        n = len(fs)
        for mask in range(1, 2 ** n - 1):
            sub = sorted(fs[i] for i in range(n) if mask >> i & 1)
            subs.add("*".join(sub))
        for s in sorted(subs):
            if s not in labels:
                out.append((t["label"], s))
    return out


def parameter_count(terms, design):
    """Parameters of the model: intercept (unless a mixture model) + one per
    continuous term, levels-1 per categorical factor in a term."""
    levels = {f["name"]: max(1, len(f.get("levels") or []) - 1) if f["role"] in ("Categorical", "Blocking")
              else 1 for f in design.get("factors") or []}
    n = 0 if any(f["role"] == "Mixture" for f in design.get("factors") or []) else 1
    for t in terms:
        if is_random(t):
            continue
        k = 1
        for f in t["factors"]:
            k *= levels.get(f, 1)
        n += k
    return n


# ---------------------------------------------------------------------------
# writing scripts
# ---------------------------------------------------------------------------

# Fit Model with Run: the form is checked against the probe / recordings
# (tests/fixtures). Until a recorded fit script is in the fixtures, the add-in
# shows the script and asks before it runs it (see doea_core).
FIT_SCRIPT_VERIFIED = False


def fit_model_script(model, terms, y=None):
    """Fit Model script for the given terms and responses, written from the
    table's own Model script: its column references and options are kept as
    JMP wrote them; Effects lists the given terms; Run is added."""
    ys = y if y is not None else model.get("y") or []
    ycols = ", ".join(J.col_text(n) for n in ys)
    eff = ", ".join(t.get("src") or "*".join(J.col_text(f) for f in t["factors"]) for t in terms)
    parts = ["Y( %s )" % ycols, "Effects( %s )" % eff] + list(model.get("options") or [])
    parts.append("Run")
    return "Fit Model( " + ", ".join(parts) + " )"


def hidden_copy_script(table_script, copy_name):
    """New Table( ... ) script of the user's table (from Get Script) renamed and
    made invisible: the analysis runs on this copy; the user's table never
    changes. Returns '' if the text does not start with New Table( "...", ."""
    t = _s(table_script)
    m = re.match(r'\s*New Table\(\s*"', t)
    if not m:
        return ""
    j = m.end()
    while j < len(t) and t[j] != '"':
        j += 3 if t.startswith("\\!", j) else 1
    if j >= len(t):
        return ""
    name = _s(copy_name).replace('"', "'")
    return 'New Table( "%s", Invisible%s' % (name, t[j + 1:])


def _present(v):
    return v is not None and v != "" and v != []


def public_design(design):
    """The design definition as the model may see it: no values, no scripts."""
    d = design or {}
    model = d.get("model") or {}
    return {
        "table": d.get("table"),
        "design_type": d.get("design_type"),
        "runs": d.get("n_rows"),
        "factors": [{k: v for k, v in f.items() if _present(v)} for f in d.get("factors") or []],
        "responses": [{k: v for k, v in r.items() if _present(v) and k != "has_limits"}
                      for r in d.get("responses") or []],
        "whole_plot_column": d.get("whole_plot") or "",
        "planned_model": {"responses": model.get("y") or [], "terms": [t["label"] for t in model.get("terms") or []],
                          "personality": model.get("personality") or "",
                          "no_intercept": model.get("no_intercept") or 0},
        "excluded_rows": d.get("excluded_rows") or [],
    }


def design_summary(design):
    """Short text for the chat and the side panel."""
    d = design or {}
    f = d.get("factors") or []
    roles = {}
    for x in f:
        roles[x["role"].lower()] = roles.get(x["role"].lower(), 0) + 1
    parts = ["%d %s" % (n, r) for r, n in roles.items()]
    m = d.get("model") or {}
    s = "%s: %d runs, %d factors (%s), %d responses" % (
        d.get("design_type") or "DOE table", d.get("n_rows") or 0, len(f), ", ".join(parts), len(d.get("responses") or []))
    if m.get("ok"):
        s += ", planned model with %d terms" % len(m.get("terms") or [])
    if d.get("whole_plot"):
        s += ", split-plot (whole plots: %s)" % d["whole_plot"]
    return s


def to_json(obj):
    return json.dumps(obj, ensure_ascii=False)
