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
               "names, ranges, units, goals, limits, model terms), your answers and notes, and, after you agree, "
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
        "table": "",
        "design": None,
        "context": {"goal": "", "notes": [], "important_response": "", "smallest_effect": "",
                    "run_notes": [], "interviewer": None},
        "checks": [],
        "models": {},
        "fits": [],
        "proposals": [],
        "decisions": [],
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
# view model for JSL (strings / ints only)
# ---------------------------------------------------------------------------

def view(state_json):
    st = _load_state(state_json)
    stage = st["stage"]
    idx = STAGES.index(stage)
    q = st.get("last_question") or {}
    v = {
        "stage": stage,
        "stage_label": STAGE_LABELS[stage],
        "stage_index": idx,
        "n_stages": len(STAGES),
        "progress": " ".join("\u25cf" if i <= idx else "\u25cb" for i in range(len(STAGES))),
        "stage_lines": ["%d  %s" % (i, STAGE_LABELS[s]) for i, s in enumerate(STAGES)],
        "stage_marks": ["done" if i < idx else ("now" if i == idx else "todo") for i in range(len(STAGES))],
        "table": _s(st.get("table")),
        "message": _s(st.get("last_message")),
        "question_text": _s(q.get("text")),
        "answer_type": _s(q.get("answer_type")) or "free_text",
        "options": [_s(o) for o in (q.get("options") or [])],
        "turn": int(st.get("turn") or 0),
        "disclaimer": AI_DISCLAIMER,
        "data_notice": DATA_NOTICE,
        "model_name": _s((st.get("environment") or {}).get("model_name")),
    }
    return v


_SECTION_KEYS = {
    "header": ["stage", "stage_label", "stage_index", "progress", "table"],
    "stages": ["stage_lines", "stage_marks"],
    "question": ["question_text", "answer_type", "options", "turn"],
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
