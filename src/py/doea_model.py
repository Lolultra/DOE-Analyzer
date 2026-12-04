"""
doea_model.py - the current model of every response, and reduction proposals

state["models"] = {response: {"terms": [term dicts], "locked": [labels],
                              "removed": [labels], "final": 0/1, "needs_fit": 0/1}}

Reduction follows common DOE practice: backward elimination, ONE term per
step, the term with the largest p-value above alpha, respecting strong effect
heredity (a term stays while a higher-order term contains it). Never removed:
random effects (whole plots), mixture components (a Scheffe model needs every
component), and terms the user chose to keep (locked). Code proposes; the user
accepts or rejects each proposal; JMP refits.
"""

import doea_design as D
import doea_jsl as J
from doea_util import fmt_p


def initial_models(design):
    """Models from the table's Model script; main effects if it is unusable."""
    d = design or {}
    m = d.get("model") or {}
    out = {}
    for r in d.get("responses") or []:
        if m.get("ok") and r["name"] in (m.get("y") or []):
            terms = [dict(t) for t in m["terms"]]
            source = "Model script"
        else:
            terms = [{"label": f["name"], "factors": [f["name"]], "attrs": [], "nested": [],
                      "src": J.col_text(f["name"])} for f in d.get("factors") or []]
            source = "main effects (no usable Model script)"
        out[r["name"]] = {"terms": terms, "locked": [], "removed": [], "final": 0, "needs_fit": 1,
                          "source": source}
    return out


def removable(term, terms, design, locked):
    if D.is_random(term) or D.is_mixture_main(term, design) or term["label"] in (locked or []):
        return False
    return not any(D.contains(other, term) for other in terms if other is not term)


def propose(models, facts, design, settings, next_id=1):
    """One proposal per response whose current fit has a removable term with
    p > alpha. Returns (proposals, finals): finals = responses whose model
    needs no further reduction."""
    alpha = float((settings or {}).get("alpha") or 0.05)
    by_resp = {f["response"]: f for f in facts or []}
    proposals, finals = [], []
    k = int(next_id)
    for resp, mod in (models or {}).items():
        f = by_resp.get(resp)
        if not f or mod.get("needs_fit"):
            continue
        pvals = {t["term"]: t.get("p") for t in f.get("terms") or []}
        cands = []
        for t in mod["terms"]:
            p = pvals.get(t["label"])
            if p is not None and p > alpha and removable(t, mod["terms"], design, mod.get("locked")):
                cands.append((p, t))
        if not cands:
            finals.append(resp)
            continue
        # largest p; on a tie the higher-order term goes first (interactions before main effects)
        p, t = max(cands, key=lambda x: (x[0], len(x[1]["factors"])))
        tid = next((x["id"] for x in f["terms"] if x["term"] == t["label"]), "")
        proposals.append({
            "id": "P%d" % k, "kind": "remove_term", "response": resp, "term": t["label"], "p": p,
            "fact_ref": tid, "fit_id": f["id"],
            "title": "Remove %s from the %s model" % (t["label"], resp),
            "detail": "p = %s, above alpha = %s; no other term in the model contains it." % (fmt_p(p), alpha),
            "in_jmp": "In JMP you would do the same in the report: Effect Summary, select %s, click Remove."
                      % t["label"],
        })
        k += 1
    return proposals, finals


def apply_decision(models, proposal, action):
    """accept: drop the term and mark the response for a refit; reject: keep the
    term for good (locked). Returns (models, decision text)."""
    resp, term = proposal["response"], proposal["term"]
    mod = models.get(resp)
    if not mod:
        return models, ""
    if action == "accept":
        mod["terms"] = [t for t in mod["terms"] if t["label"] != term]
        mod["removed"].append(term)
        mod["needs_fit"] = 1
        mod["final"] = 0
        return models, "Removed %s from the %s model (p = %s)." % (term, resp, fmt_p(proposal.get("p")))
    if term not in mod["locked"]:
        mod["locked"].append(term)
    return models, "Kept %s in the %s model although p = %s (your decision)." % (term, resp, fmt_p(proposal.get("p")))


def fit_groups(models):
    """Responses with the same terms can be fitted in one launch:
    [(responses, terms)]."""
    groups = []
    for resp, mod in (models or {}).items():
        key = [t["label"] for t in mod["terms"]]
        for g in groups:
            if [t["label"] for t in g[1]] == key:
                g[0].append(resp)
                break
        else:
            groups.append(([resp], mod["terms"]))
    return groups


def fit_scripts(models, design):
    """[{"responses", "script"}] - one Fit Model script per group of responses."""
    model = (design or {}).get("model") or {}
    return [{"responses": rs, "script": D.fit_model_script(model, terms, rs)} for rs, terms in fit_groups(models)]
