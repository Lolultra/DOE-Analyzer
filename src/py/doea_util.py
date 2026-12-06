"""
doea_util.py - small helpers shared by the DOE Analyzer Python modules

Values returned to JSL via Python Get() are restricted to str, int and
lists/dicts of those (no None, no bool, no float NaN), so the JSL side never
has to guess how a value was converted. Floats are returned as strings.
"""

import json
import re


def _s(x):
    """Any value -> clean string ('' for None)."""
    if x is None:
        return ""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, float):
        if x != x:  # NaN
            return ""
        if x == int(x) and abs(x) < 1e15:
            return str(int(x))
        return "%.6g" % x
    if isinstance(x, (list, tuple)):
        return ", ".join(_s(v) for v in x)
    if isinstance(x, dict):
        return json.dumps(x, ensure_ascii=False)
    return str(x).strip()


def _num(x):
    """Value -> float or None. Accepts '60', '60 C', '1e-3', '1,5' (decimal comma),
    and JMP p-value texts such as '<.0001' or '0.0123*'."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        if isinstance(x, float) and x != x:
            return None
        return float(x)
    s = str(x).strip().rstrip("*").strip()
    if s.startswith("<") or s.startswith(">"):
        s = s[1:].strip()
    if s == "" or s in (".", "null", "None", "NA", "n/a"):
        return None
    m = re.match(r"^\s*([-+]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][-+]?\d+)?)", s)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def _int(x, default=0):
    v = _num(x)
    return int(v) if v is not None else default


def _enum(x, allowed, default=None):
    """Case/space-insensitive enum match."""
    if x is None:
        return default
    key = re.sub(r"[\s_\-]+", "", str(x)).lower()
    for a in allowed:
        if re.sub(r"[\s_\-]+", "", a).lower() == key:
            return a
    return default


def _truthy(x):
    if isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return x == 1
    return str(x).strip().lower() in ("true", "1", "yes")


def _list(x):
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        return [p.strip() for p in re.split(r"[;\n]", x) if p.strip()]
    return [x]


def _key(name):
    return re.sub(r"\s+", " ", _s(name)).strip().lower()


def fmt(v, digits=4):
    """Number -> short text for people and the model (4 significant digits)."""
    if v is None:
        return ""
    if isinstance(v, (int,)) and not isinstance(v, bool):
        return str(v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        return _s(v)
    if f != f:
        return ""
    if f == int(f) and abs(f) < 1e9:
        return str(int(f))
    if abs(f) < 1e-4 and f != 0:
        return "%.2e" % f
    return ("%%.%dg" % digits) % f


def fmt_p(p):
    """p-value as JMP shows it: <.0001 at or below 0.0001 (a report text
    '<.0001' is read as 0.0001)."""
    if p is None:
        return ""
    if p <= 0.0001:
        return "<.0001"
    return "%.4f" % p


def loads(text, default):
    try:
        v = json.loads(text) if text else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def jsl_safe(obj):
    """Make a value safe for Python Get(): floats -> str, None -> '', bool -> int."""
    if obj is None:
        return ""
    if isinstance(obj, bool):
        return 1 if obj else 0
    if isinstance(obj, float):
        return fmt(obj, 6)
    if isinstance(obj, int):
        return obj
    if isinstance(obj, dict):
        return {str(k): jsl_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsl_safe(v) for v in obj]
    return str(obj)


# ---------------------------------------------------------------------------
# JSON in LLM replies
# ---------------------------------------------------------------------------

def extract_json(text):
    """Find the JSON object in an LLM reply. Returns (obj, error_string)."""
    if text is None:
        return None, "empty reply"
    t = str(text).strip()
    if not t:
        return None, "empty reply"
    t = re.sub(r"^```(?:json|JSON)?\s*", "", t)
    t = re.sub(r"\s*```\s*$", "", t)
    try:
        obj = json.loads(t)
        if isinstance(obj, dict):
            return obj, ""
    except Exception:
        pass
    start = t.find("{")
    end = t.rfind("}")
    if start < 0 or end <= start:
        return None, "no JSON object found in the reply"
    candidate = t[start:end + 1]
    try:
        obj = json.loads(candidate)
    except Exception as e:
        # common LLM slip: trailing commas
        fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
        try:
            obj = json.loads(fixed)
        except Exception:
            obj = _python_literal(fixed)
            if obj is None:
                return None, "invalid JSON: %s" % str(e)
    if not isinstance(obj, dict):
        return None, "top-level JSON value is not an object"
    return obj, ""


def _python_literal(text):
    """Last resort for replies written with single quotes (can happen when the
    transport replaced double quotes): parse as a Python literal."""
    import ast
    t = re.sub(r"\btrue\b", "True", text)
    t = re.sub(r"\bfalse\b", "False", t)
    t = re.sub(r"\bnull\b", "None", t)
    try:
        v = ast.literal_eval(t)
        return v if isinstance(v, dict) else None
    except Exception:
        return None
