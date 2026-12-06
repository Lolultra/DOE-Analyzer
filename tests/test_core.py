"""doea_core: state, view, chat, sessions, settings folder, model table copy."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, os.path.join(SRC, "py"))
import doea_core as c  # noqa: E402
import doea_util as u  # noqa: E402

# 1) state and view
st = c.new_state()
v = c.view(st)
assert v["stage"] == "load" and v["stage_index"] == 0 and v["n_stages"] == 10, v
assert v["stage_marks"][0] == "now" and v["stage_marks"][1] == "todo"
assert len(v["stage_lines"]) == 10 and v["stage_lines"][3].startswith("3  ")
assert "measured data" in v["data_notice"] and "Graphs are not sent" in v["data_notice"]
bad = c._load_state('{"stage": "nonsense", "consent": 5}')
assert bad["stage"] == "load" and bad["consent"]["results"] == 0
st2 = c.set_environment(st, "JMP Pro", "19.1.0", "Claude (claude-sonnet-5-5)")
assert c.is_pro(json.loads(st2)) and not c.is_pro(json.loads(st))
print("state and view ok")


def jsl_ok(x):
    """Python Get() values: str, int, lists/dicts of those (no float, None, bool)."""
    if isinstance(x, bool) or x is None or isinstance(x, float):
        return False
    if isinstance(x, (str, int)):
        return True
    if isinstance(x, list):
        return all(jsl_ok(i) for i in x)
    if isinstance(x, dict):
        return all(isinstance(k, str) and jsl_ok(i) for k, i in x.items())
    return False


assert jsl_ok(v), v

# 2) ui_update redraws only what changed
chat = c.add_chat("[]", "system", "Welcome to **DOE Analyzer**.", "")
up = c.ui_update(st, chat, 0, "{}")
assert all(x == 1 for x in up["changed"].values()) and "DOE Analyzer" in up["chat_html"]
up2 = c.ui_update(st, chat, 0, json.dumps(up["sigs"]))
assert all(x == 0 for x in up2["changed"].values()) and up2["chat_html"] == ""
up3 = c.ui_update(st, chat, 1, json.dumps(up["sigs"]))
assert up3["changed"]["chat"] == 1 and "thinking" in up3["chat_html"]
assert jsl_ok(up) and jsl_ok(up3)
chat2 = c.add_chat(chat, "user", "<b>not bold</b>", "")
assert "&lt;b&gt;" in json.loads(chat2)[-1]["html"]
chat3 = c.add_chat(chat2, "system", "Problem: something failed", "")
assert "problem" in c.render_chat_html(chat3)
print("ui_update and chat ok")

# 3) sessions round trip
sess = c.make_session(st2, chat, "[]", "Claude")
r = c.read_session(sess)
assert r["ok"] == 1 and json.loads(r["state_json"])["environment"]["jmp_version"] == "19.1.0"
assert c.read_session('{"app": "DOE Interviewer"}')["ok"] == 0
assert c.read_session("not json")["ok"] == 0
print("sessions ok")

# 4) settings folder and DOE Interviewer's model table
tmp = tempfile.mkdtemp()
for k in ("APPDATA", "HOME"):
    os.environ[k] = tmp
cfg = c.config_dir()
assert cfg.endswith("DOE Analyzer/") and os.path.isdir(os.path.join(cfg, "sessions")), cfg
assert c.interviewer_models() == ""
assert c.copy_interviewer_models(cfg) == 0
idir = os.path.join(os.path.dirname(cfg.rstrip("/")), "DOE Interviewer")
os.makedirs(idir, exist_ok=True)
with open(os.path.join(idir, "model_list.jmp"), "wb") as f:
    f.write(b"JMP table bytes")
assert c.interviewer_models().endswith("DOE Interviewer/model_list.jmp")
assert c.copy_interviewer_models(cfg) == 1
assert open(os.path.join(cfg, "model_list.jmp"), "rb").read() == b"JMP table bytes"
assert c.copy_interviewer_models(cfg) == 0          # never overwrites
assert c.connector_name("doei_openai") == "doea_openai" and c.connector_name("doea_local") == "doea_local"
assert c.connector_name("none") == "none"
print("model table copy ok")

# 5) packages, temp folder
assert c.package_status("none")["ok"] == 1
ps = c.package_status("surely-not-installed-xyz", "")
assert ps["installed"] == 0 and ps["install_spec"] == "surely-not-installed-xyz"
assert c.package_status("openai", "1.0.0")["install_spec"] == "openai>=1.66.0"   # pin below minimum ignored
assert "jpip" in c.install_help("openai>=2")
t = c.safe_temp_dir(tempfile.gettempdir())
assert t.endswith("/") and os.path.isdir(t)
print("environment helpers ok")

# 6) util
assert u._num("<.0001") == 0.0001 and u._num("0.0123*") == 0.0123 and u._num("1,5") == 1.5
assert u._num(".") is None and u._num("abc") is None and u._num(".25") == 0.25
assert u.fmt_p(0.00001) == "<.0001" and u.fmt_p(0.03456) == "0.0346"
assert u.fmt(3.14159) == "3.142" and u.fmt(20.0) == "20" and u.fmt(None) == ""
assert u.jsl_safe({"a": 1.5, "b": None, "c": True, "d": [2.0]}) == {"a": "1.5", "b": "", "c": 1, "d": ["2"]}
obj, err = u.extract_json('```json\n{"message": "hi",}\n```')
assert obj == {"message": "hi"} and err == "", (obj, err)
obj, err = u.extract_json("{'message': 'single quotes', 'ok': true}")
assert obj == {"message": "single quotes", "ok": True}, obj
assert u.extract_json("no json")[0] is None
print("util ok")

# 7) the build embeds every Python module, connector and prompt, all ASCII
sys.path.insert(0, os.path.join(ROOT, "build"))
import build  # noqa: E402
emb = build.embedded_files()
for f in os.listdir(os.path.join(SRC, "py")):
    if f.endswith(".py"):
        assert "py/" + f in emb, f
for f in os.listdir(os.path.join(SRC, "connectors")):
    if f.endswith(".py"):
        assert "connectors/" + f in emb, f
for rel in emb:
    text = open(os.path.join(SRC, rel), encoding="utf-8").read()
    bad = [ch for ch in text if ord(ch) > 127]
    assert not bad, (rel, bad[:5])
print("build file list ok")
print("ALL OK")

# 8) prompts: placeholders, ASCII, no JSL comment openers; compact prompt fits the JMP model
for name in ("system_analyzer.txt", "system_compact.txt"):
    t = open(os.path.join(SRC, "prompts", name), encoding="utf-8").read()
    assert "{{LANGUAGE}}" in t and "{{USER_LEVEL}}" in t and "/*" not in t and "{F1.rsq}" in t, name
    assert '"message"' in t and '"claims"' in t and '"ready"' in t, name
print("prompts ok")
print("ALL OK")
