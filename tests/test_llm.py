"""LLM layer: retries, signature fallback, env: keys, local server connector, prompt limits."""
import os, sys, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(SRC, "py"))
import threading, http.server
import doea_llm

# 1) Report-Chat-style connector: signature fallback + retry on 429
r = doea_llm.call(os.path.join(HERE, "fakeconn"), "rc_style", "k", "m", "sys", "[]", "flat", 100, 1, "", 2)
print("rc_style:", r["ok"], r["attempts"], r["text"][:30])
assert r["ok"] == 1 and r["attempts"] == 2

# 2) env: key
os.environ["DOEA_TEST_KEY"] = "secret"
assert doea_llm.resolve_key("env:DOEA_TEST_KEY") == "secret"

# 3) local connector against a mock OpenAI-compatible server (rejects response_format first)
seen = []
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):   # model list for the automatic choice
        body = {"data": [{"id": "nomic-embed-text"}, {"id": "llama3.1:8b"}]}
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(body).encode())
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(body)
        if "response_format" in body:
            self.send_response(400); self.end_headers(); self.wfile.write(b'{"error":"no json mode"}'); return
        reply = {"id": "x", "choices": [{"message": {"content": '```json\n{"phase":"industry","message":"Hello","question":{"text":"Which industry?","answer_type":"single_choice","options":["Pharma","Chemicals","Food"]}}\n```'}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 10, "completion_tokens": 20}}
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(reply).encode())
    def log_message(self, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/v1" % srv.server_port
cdir = os.path.join(SRC, "connectors")
t = doea_llm.test(cdir, "doea_local", "not_needed", "llama", base)
print("local test:", t["ok"], t["error"])
t = doea_llm.test(cdir, "doea_local", "not_needed", "", base)
assert t["ok"] == 1 and t["model"] == "llama3.1:8b" and seen[-1]["model"] == "llama3.1:8b", t
msgs3 = json.dumps([{"role": "user", "content": "Start"}])
r = doea_llm.call(cdir, "doea_local", "not_needed", "llama", "SYSTEM", msgs3, "flat", 4000, 1, base, 2)
print("local call:", r["ok"], r["output_tokens"], seen[-1]["messages"][0]["role"])
assert r["ok"] == 1 and seen[-1]["messages"][0]["role"] == "system" and '"message":"Hello"' in r["text"]

# 4) unknown connector -> clean error
r = doea_llm.call(cdir, "none", "", "m", "", "[]", "x")
print("none:", r["ok"], r["error"][:60])

# 6) cloud connectors against stub SDKs (tests/stubs)
sys.path.insert(0, os.path.join(HERE, "stubs"))
msgs = json.dumps([{"role": "assistant", "content": "x"}, {"role": "user", "content": "hi"}, {"role": "user", "content": "again"}])
for conn in ("doea_openai", "doea_anthropic", "doea_gemini"):
    r = doea_llm.call(cdir, conn, "k", "m", "SYS", msgs, "flat", 500, 1, "", 0)
    print(conn, r["ok"], r["error"])
    assert r["ok"] == 1, conn
r = doea_llm.test(cdir, "doea_anthropic", "k", "claude-sonnet-5-5", "https://gateway.example/anthropic")
assert r["ok"] == 1

# 7) Claude in Microsoft Foundry (Azure): same connector, chosen by the base_url host
import doea_anthropic as da
for given in ("https://acme.services.ai.azure.com/anthropic",
              "https://acme.services.ai.azure.com/anthropic/v1/messages",
              "https://acme.services.ai.azure.com/"):
    c = da._client("AZ-KEY", {"base_url": given})
    assert type(c).__name__ == "AnthropicFoundry", given
    assert c.kw["base_url"] == "https://acme.services.ai.azure.com/anthropic", (given, c.kw["base_url"])
    assert c.kw["api_key"] == "AZ-KEY"
assert type(da._client("k", {"base_url": "https://gateway.example/anthropic"})).__name__ == "Anthropic"
assert type(da._client("k", {})).__name__ == "Anthropic"
r = doea_llm.test(cdir, "doea_anthropic", "AZ-KEY", "my-claude-deployment", "https://acme.services.ai.azure.com/anthropic")
assert r["ok"] == 1, r
print("azure foundry routing ok")

# 7b) automatic model choice: empty model = newest suitable model; a retired
#     model is replaced and the user is told; Azure needs the deployment name
for conn, want in (("doea_openai", "gpt-5.6"), ("doea_anthropic", "claude-sonnet-5-5"), ("doea_gemini", "gemini-2.5-pro")):
    r = doea_llm.test(cdir, conn, "k", "", "")
    assert r["ok"] == 1 and r["model"] == want and want in r["model_note"], (conn, r)
r = doea_llm.test(cdir, "doea_openai", "k", "retired-model", "")
assert r["ok"] == 1 and r["model"] == "gpt-5.6" and "not available any more" in r["model_note"], r
r = doea_llm.test(cdir, "doea_anthropic", "k", "claude-retired", "")
assert r["ok"] == 1 and r["model"] == "claude-sonnet-5-5", r
r = doea_llm.test(cdir, "doea_openai", "k", "gpt-5.5", "")
assert r["ok"] == 1 and r["model"] == "gpt-5.5" and r["model_note"] == "", r      # explicit model kept
r = doea_llm.test(cdir, "doea_openai", "k", "", "https://acme.openai.azure.com/openai/v1/")
assert r["ok"] == 0 and "deployment name" in r["error"], r
r = doea_llm.test(cdir, "doea_local", "k", "", "https://<your-gateway>/v1")
assert r["ok"] == 0 and "example address" in r["error"], r
L = lambda *ids: [{"id": i, "created": n} for n, i in enumerate(ids)]
assert doea_llm.pick_model("openai", L("gpt-4o", "gpt-4o-mini", "dall-e-3")) == "gpt-4o"
assert doea_llm.pick_model("gemini", L("gemini-3-pro-preview", "gemini-3.1-flash")) == "gemini-3-pro-preview"
assert doea_llm.pick_model("local", L("nomic-embed-text", "llama3.1:8b")) == "llama3.1:8b"
assert doea_llm.pick_model("anthropic", []) == ""
assert doea_llm.model_missing("Error code: 404 - model: x") and not doea_llm.model_missing("401 Unauthorized")
print("automatic model choice ok")
print("ALL OK")

# 8) background jobs: JMP stays responsive while waiting
import time
fake = os.path.join(HERE, "fakeconn")
args = json.dumps({"connector_dir": fake, "connector_file": "slow_conn", "api_key": "", "model": "0.6",
                   "system": "", "messages_json": "[]", "flat_prompt": "x", "max_tokens": 100,
                   "json_mode": 1, "base_url": "", "max_retries": 0})
job = doea_llm.start("call", args)
first = doea_llm.poll(job)
assert first["done"] == 0 and first["result"] == {}, first
t0 = time.time()
while True:
    p = doea_llm.poll(job)
    if p["done"]:
        break
    assert time.time() - t0 < 5
    time.sleep(0.05)
assert p["result"]["ok"] == 1 and "done" in p["result"]["text"], p
assert doea_llm.poll(job)["result"]["ok"] == 0          # finished jobs are removed
job = doea_llm.start("call", args.replace('"0.6"', '"1.0"'))
doea_llm.cancel(job)
assert doea_llm.poll(job)["done"] == 1 and "cancelled" in doea_llm.poll(job)["result"]["error"]
job = doea_llm.start("test", json.dumps({"connector_dir": fake, "connector_file": "slow_conn", "api_key": "",
                                         "model": "m", "base_url": ""}))
time.sleep(0.3)
assert doea_llm.poll(job)["result"]["ok"] == 1
print("background jobs ok")

# 9) JMP-provided model over Python HTTPS (mock server) + transport error flag
calls = []
class J(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append((self.path, body))
        if self.path.startswith("/session/"):
            reply = {"status": "success", "data": {"session_id": "abc123"}}
        else:
            reply = {"status": "success", "data": {"openai_response": '{"message":"hi \\"quoted\\""}'}}
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(reply).encode())
    def log_message(self, *a): pass
js = http.server.HTTPServer(("127.0.0.1", 0), J)
threading.Thread(target=js.serve_forever, daemon=True).start()
base_j = "http://127.0.0.1:%d" % js.server_port
r = doea_llm.jmp_query(base_j + "/session/reportchat", base_j + "/extensions/reportchat/", "", 'say "hi"')
assert r["ok"] == 1 and r["session_id"] == "abc123" and r["transport_error"] == 0, r
assert calls[0][1] == {"name": "submit_query"} and calls[1][0] == "/extensions/reportchat/abc123"
assert calls[1][1] == {"response_source": "default", "prompt": 'say "hi"'}
r = doea_llm.jmp_query("http://127.0.0.1:1/session", "http://127.0.0.1:1/q/", "", "x", timeout=2)
assert r["ok"] == 0 and r["transport_error"] == 1, r
print("jmp model over python ok")
print("ALL OK")

# 10) Claude prompt caching: long system prompts are sent as a cached block,
#     with a plain retry when a gateway rejects cache_control
import anthropic as _stub
long_sys = "x" * 4000
r = doea_llm.call(cdir, "doea_anthropic", "k", "m", long_sys, "[]", "hi", 100, 1, "", 0)
assert r["ok"] == 1 and isinstance(_stub.LAST["system"], list)
assert _stub.LAST["system"][0]["cache_control"] == {"type": "ephemeral"}
_stub.FAIL_CACHE["on"] = True
r = doea_llm.call(cdir, "doea_anthropic", "k", "m", long_sys, "[]", "hi", 100, 1, "", 0)
assert r["ok"] == 1 and isinstance(_stub.LAST["system"], str), _stub.LAST.get("system")
_stub.FAIL_CACHE["on"] = False
r = doea_llm.call(cdir, "doea_anthropic", "k", "m", "short", "[]", "hi", 100, 1, "", 0)
assert isinstance(_stub.LAST["system"], str)
print("prompt caching ok")
print("ALL OK")

# 11) network problems are classified; certificate store activation is safe without truststore
assert doea_llm.network_hint("SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed") == "ssl"
assert doea_llm.network_hint("APIConnectionError: Connection error.") == "proxy"
assert doea_llm.network_hint("Error code: 401 invalid x-api-key") == ""
res = doea_llm.use_system_certificates()
assert res["active"] in (0, 1)
r = doea_llm.call("/nonexistent", "none", "", "m", "", "[]", "x")
assert "network" in r
print("network hints ok")
print("ALL OK")
