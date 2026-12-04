"""
doea_local.py - any OpenAI-compatible /chat/completions endpoint
(Ollama, LM Studio, vLLM, Azure-style gateways, AnythingLLM's OpenAI endpoint).

Uses only the Python standard library, so no package install is needed.
config["base_url"] e.g. http://localhost:11434/v1  (Ollama)
                        http://localhost:1234/v1   (LM Studio)
Contract: see doea_openai.py.
"""
import json
import urllib.request
import urllib.error
from doea_common import result, chat_messages

PROVIDER = "local"


def test_connection(api_key, model, config=None):
    return send_request(api_key, model, "Reply with only: OK",
                        system="You are a connection test. Reply with only OK.", max_tokens=16, config=config)


def list_models(api_key, config=None):
    """[{id, created}] from GET <base_url>/models (Ollama, LM Studio, most gateways)."""
    base = ((config or {}).get("base_url") or "http://localhost:11434/v1").rstrip("/")
    req = urllib.request.Request(base + "/models", method="GET")
    if api_key and api_key not in ("not_needed", "none"):
        req.add_header("Authorization", "Bearer " + api_key)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = json.loads(r.read().decode("utf-8"))
    return [{"id": str(d.get("id", "")), "created": int(d.get("created") or 0)}
            for d in (raw.get("data") or []) if d.get("id")]


def _post(url, api_key, body, timeout=300):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if api_key and api_key not in ("not_needed", "none"):
        req.add_header("Authorization", "Bearer " + api_key)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def send_request(api_key, model, prompt, system=None, messages=None, max_tokens=4000,
                 json_mode=False, config=None):
    cfg = config or {}
    base = (cfg.get("base_url") or "http://localhost:11434/v1").rstrip("/")
    url = base + "/chat/completions"
    msgs = ([{"role": "system", "content": system}] if system else []) + chat_messages(prompt, messages)
    body = {"model": model, "messages": msgs, "max_tokens": int(max_tokens), "temperature": 0.2}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        try:
            raw = _post(url, api_key, body)
        except urllib.error.HTTPError as e:
            if json_mode and e.code in (400, 422):
                body.pop("response_format", None)
                raw = _post(url, api_key, body)
            else:
                raise
        choice = (raw.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        usage = raw.get("usage") or {}
        return result(PROVIDER, model, ok=1, text=text, status=str(choice.get("finish_reason", "")),
                      response_id=str(raw.get("id", "")),
                      usage={"input_tokens": usage.get("prompt_tokens", 0),
                             "output_tokens": usage.get("completion_tokens", 0)})
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8")[:500]
        except Exception:
            detail = ""
        return result(PROVIDER, model, status=str(e.code), error="HTTP %s %s" % (e.code, detail))
    except Exception as e:
        return result(PROVIDER, model, error="%s: %s" % (type(e).__name__, e))
