"""Test helpers: turn a recorded table script (New Table( ... ), as JMP's
Get Script / Copy Table Script writes it) into the table description that
JSL sends to doea_design.read_design (same keys as doea_NS:describe_table)."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src", "py"))
import doea_jsl as J  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def _prop_text(node):
    """What Char( Name Expr( c << Get Property( name ) ) ) returns."""
    if node.get("t") == "str":
        return node["v"]
    return node["src"]


def describe(table_script, excluded=()):
    nt = J.find_calls(J.parse(table_script), "New Table")[0]
    info = {"table": J.value(nt["args"][0]), "columns": [], "table_vars": {}, "table_script": table_script,
            "excluded_rows": list(excluded)}
    n_rows = 0
    for a in nt["args"][1:]:
        if a.get("t") != "call":
            continue
        name = J._norm(a["name"])
        if name == "addrows":
            n_rows = int(J.value(a["args"][0]))
        elif name == "newtablevariable":
            info["table_vars"][J.value(a["args"][0])] = J.value(a["args"][1])
        elif name == "newscript" and J.value(a["args"][0]) == "Model":
            info["model_script"] = a["args"][1]["src"]
        elif name == "newcolumn":
            col = {"name": J.value(a["args"][0]), "data_type": "Numeric", "modeling_type": "Continuous",
                   "design_role": "", "factor_changes": "", "response_limits": "", "coding": "", "notes": "",
                   "units": "", "script": a["src"]}
            vals = []
            for x in a["args"][1:]:
                if x.get("t") == "name" and x["name"] in ("Numeric", "Character"):
                    col["data_type"] = x["name"]
                elif x.get("t") == "str" and x["v"] in ("Continuous", "Nominal", "Ordinal"):
                    col["modeling_type"] = x["v"]
                elif x.get("t") == "call" and J._norm(x["name"]) == "setproperty":
                    key = {"designrole": "design_role", "factorchanges": "factor_changes",
                           "responselimits": "response_limits", "coding": "coding", "notes": "notes",
                           "units": "units"}.get(J._norm(J.value(x["args"][0])))
                    if key:
                        col[key] = _prop_text(x["args"][1])
                elif x.get("t") == "call" and J._norm(x["name"]) == "setvalues":
                    vals = J.value(x["args"][0])
            if col["data_type"] == "Character":
                col["values_kind"] = "list"
                col["values_text"] = json.dumps(["" if v is None else str(v) for v in vals])
            else:
                col["values_kind"] = "json"
                col["values_text"] = json.dumps(vals)
            info["columns"].append(col)
    info["n_rows"] = n_rows
    return info
