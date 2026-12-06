"""
doea_grounding.py - every number in an explanation comes from JMP

The model writes references instead of numbers: {F1.T3.p}, {F1.rsq}. The app
replaces them with JMP's values. Checks on a reply:
- unknown references                     -> fatal (repair retry)
- claims that contradict the fact sheet  -> fatal (repair retry)
  ("active" needs p <= alpha, "positive" needs estimate > 0, ...)
- decimal numbers typed into the text that match no fact and no design value
                                         -> fatal (repair retry)
- settings outside the tested ranges     -> warning shown with the reply
"""

import re

import doea_facts as F
from doea_util import _num, _s, fmt

REF = re.compile(r"\{(F\d+(?:\.T\d+)?\.[a-z_]+)\}")
CLAIMS = ["active", "inactive", "positive", "negative", "curvature"]


def render(text, idx):
    """Replace {ref} by its value. Returns (text, unknown refs)."""
    unknown = []

    def sub(m):
        ref = m.group(1)
        if ref in idx:
            return F.format_ref(ref, idx[ref])
        unknown.append(ref)
        return "[?]"

    return REF.sub(sub, _s(text)), unknown


_NUM = re.compile(r"(?<![\w.{])[-+]?(?:\d+\.\d+|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])")


def stray_numbers(text, idx, allowed=()):
    """Decimal numbers written into the text (outside references) that match no
    fact (in any common rounding) and no allowed design value. Integers are
    allowed: run counts, row numbers, factor levels, list numbers."""
    plain = REF.sub(" ", _s(text))
    values = [float(v) for v in idx.values() if v is not None] + [float(a) for a in allowed if a is not None]
    out = []
    for m in _NUM.finditer(plain):
        x = _num(m.group(0))
        if x is None:
            continue
        ok = False
        for v in values:
            for cand in (v, abs(v)):
                if abs(cand - x) <= max(5e-4 * abs(cand), 0.5 * 10 ** (-_decimals(m.group(0)))):
                    ok = True
                    break
            if ok:
                break
        if not ok:
            out.append(m.group(0))
    return out


def _decimals(s):
    s = s.lower().split("e")[0]
    return len(s.split(".")[1]) if "." in s else 0


def check_claims(claims, facts, alpha):
    """claims: [{"ref": "F1.T3", "claim": "active"}]. Returns the problems."""
    terms = {t["id"]: t for f in facts or [] for t in f.get("terms") or []}
    probs = []
    for c in claims or []:
        if not isinstance(c, dict):
            probs.append("claims must be objects with ref and claim")
            continue
        ref, claim = _s(c.get("ref")), _s(c.get("claim")).lower()
        if claim not in CLAIMS:
            probs.append("claim '%s' for %s is not one of %s" % (claim, ref, ", ".join(CLAIMS)))
            continue
        t = terms.get(ref)
        if t is None:
            probs.append("claim for unknown term %s" % ref)
            continue
        p, est = t.get("p"), t.get("estimate")
        if claim == "active" and (p is None or p > alpha):
            probs.append("%s (%s) is called active, but p = %s is above alpha %s" % (ref, t["term"], fmt(p), alpha))
        elif claim == "inactive" and p is not None and p <= alpha:
            probs.append("%s (%s) is called inactive, but p = %s is at or below alpha %s"
                         % (ref, t["term"], fmt(p), alpha))
        elif claim in ("positive", "negative"):
            if est is None:
                probs.append("%s (%s) has no single estimate (categorical term?); describe its levels instead"
                             % (ref, t["term"]))
            elif (claim == "positive") != (est > 0):
                probs.append("%s (%s) is called %s, but its estimate is %s" % (ref, t["term"], claim, fmt(est)))
        elif claim == "curvature" and t.get("kind") not in ("quadratic", "cubic"):
            probs.append("%s (%s) is not a quadratic term" % (ref, t["term"]))
    return probs


def check_settings(settings, design):
    """settings: [{"factor", "value"}] the model recommends -> warnings for
    values outside the tested range (extrapolation)."""
    fs = {f["name"]: f for f in (design or {}).get("factors") or []}
    out = []
    for s in settings or []:
        if not isinstance(s, dict):
            continue
        f = fs.get(_s(s.get("factor")))
        x = _num(s.get("value"))
        if f is None or x is None or f.get("low") is None:
            continue
        if not (f["low"] <= x <= f["high"]):
            out.append("%s = %s is outside the tested range %s to %s: that is extrapolation, not a result."
                       % (f["name"], fmt(x), fmt(f["low"]), fmt(f["high"])))
    return out


def design_numbers(design, extra=()):
    """Numbers the model may write freely: factor ranges and levels, limits."""
    out = list(extra)
    for f in (design or {}).get("factors") or []:
        out += [f.get("low"), f.get("high")] + [x for x in f.get("levels") or [] if isinstance(x, (int, float))]
        if f.get("low") is not None and f.get("high") is not None:
            out.append(0.5 * (f["low"] + f["high"]))
    for r in (design or {}).get("responses") or []:
        out += [r.get("lower"), r.get("upper"), r.get("target")]
    return [x for x in out if x is not None]
