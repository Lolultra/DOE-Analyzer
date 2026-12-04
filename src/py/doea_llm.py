"""
doea_llm.py - provider-neutral LLM call for DOE Analyzer

Same architecture as LLM Report Chat: one connector module per provider in
connectors/, each exposing

    test_connection(api_key, model, config=None)
    send_request(api_key, model, prompt, system=None, messages=None,
                 max_tokens=4000, json_mode=False, config=None)

and returning the normalized dictionary
    {ok, provider, model, text, status, response_id, usage, error, raw}

This wrapper adds what DOE Analyzer needs on top:
- API key indirection: a key written as  env:MY_VAR  is read from the
  environment variable MY_VAR, so no secret has to live in the model table
- retry with backoff for rate limits, overload and timeouts
- a result that is safe to Python Get() into JSL (strings/ints only)
"""

import os
import sys
import time
import json
import importlib

# ---------------------------------------------------------------------------
# company networks: use the computer's certificate store (truststore), so
# HTTPS through inspecting proxies works like in the browser and in JMP.
# Proxies: the SDKs honour HTTPS_PROXY / HTTP_PROXY / NO_PROXY.
# ---------------------------------------------------------------------------

_TRUSTSTORE = {"active": 0, "error": ""}


def use_system_certificates():
    """Activate the OS certificate store if the package 'truststore' is
    installed. Returns {'active': 1/0, 'error': str}."""
    if _TRUSTSTORE["active"]:
        return dict(_TRUSTSTORE)
    try:
        import truststore
        truststore.inject_into_ssl()
        _TRUSTSTORE.update({"active": 1, "error": ""})
    except Exception as e:
        _TRUSTSTORE.update({"active": 0, "error": "%s: %s" % (type(e).__name__, e)})
    return dict(_TRUSTSTORE)


def network_hint(error_text):
    """'ssl' | 'proxy' | '' - what kind of network problem an error points to."""
    low = (error_text or "").lower()
    if "certificate_verify_failed" in low or "ssl" in low or "certificate" in low:
        return "ssl"
    if "proxy" in low or "getaddrinfo" in low or "name or service not known" in low or \
            "connecterror" in low or "connection error" in low or "timed out" in low or "10060" in low:
        return "proxy"
    return ""


RETRYABLE = ("429", "rate limit", "rate_limit", "overloaded", "529", "503", "502", "timeout",
             "timed out", "temporarily", "connection reset", "connection aborted")


def resolve_key(api_key):
    k = (api_key or "").strip()
    if k.lower().startswith("env:"):
        return os.environ.get(k[4:].strip(), "")
    return k


def _load_connector(connector_dir, connector_file):
    name = os.path.splitext(os.path.basename(str(connector_file or "").strip()))[0]
    if not name or name.lower() == "none":
        raise ValueError("No connector file configured for this model (python_file column).")
    if connector_dir not in sys.path:
        sys.path.insert(0, connector_dir)
    importlib.invalidate_caches()
    mod = importlib.import_module(name)
    return mod


def _safe(result, provider, model):
    """Normalize to strings/ints so JSL receives predictable values."""
    if not isinstance(result, dict):
        result = {"ok": 0, "error": "connector returned %r" % type(result)}
    usage = result.get("usage") or {}
    out = {
        "ok": 1 if result.get("ok") in (1, True) else 0,
        "provider": str(result.get("provider") or provider),
        "model": str(result.get("model") or model),
        "text": str(result.get("text") or ""),
        "status": str(result.get("status") or ""),
        "error": str(result.get("error") or ""),
        "input_tokens": int(usage.get("input_tokens") or 0) if isinstance(usage, dict) else 0,
        "output_tokens": int(usage.get("output_tokens") or 0) if isinstance(usage, dict) else 0,
        "retryable": 0,
        "attempts": 1,
        "network": "",
        "model_note": "",
    }
    if out["ok"] and not out["text"].strip():
        out["ok"] = 0
        out["error"] = "The model returned an empty answer (status: %s)." % out["status"]
    if not out["ok"]:
        low = out["error"].lower()
        out["retryable"] = 1 if any(r in low for r in RETRYABLE) else 0
        out["network"] = network_hint(out["error"])
    return out


# ---------------------------------------------------------------------------
# automatic model choice: an empty model column (or "auto") means "the newest
# suitable model of this provider"; a retired model ID is replaced the same way
# ---------------------------------------------------------------------------

import re

_MISSING_MODEL = ("not found", "not_found", "notfound", "does not exist", "404", "invalid model",
                  "unknown model", "no such model", "is not supported", "not available", "model_not_found")


def model_missing(error_text):
    low = str(error_text or "").lower()
    return "model" in low and any(w in low for w in _MISSING_MODEL)


def _ver(model_id):
    return tuple(int(x) for x in re.findall(r"\d+", model_id)[:4])


def _newest(models, key_ver=True):
    return max(models, key=lambda m: ((_ver(m["id"]) if key_ver else ()), m.get("created") or 0, -len(m["id"])))["id"]


def pick_model(kind, models):
    """Choose the model to use from a provider's model list ([{id, created}]).
    openai: newest plain GPT (gpt-5.6 > gpt-5.5), not mini/nano/pro or special models
    anthropic: newest Claude Sonnet (fast and strong), else the newest Claude
    gemini: newest stable Gemini Pro, else a preview Pro, else Flash
    local: the first text model the server lists (not an embedding model)
    Returns "" when nothing fits."""
    ms = [m for m in (models or []) if m.get("id")]
    if not ms:
        return ""
    if kind == "openai":
        gpt = [m for m in ms if m["id"].startswith("gpt-")]
        plain = [m for m in gpt if re.fullmatch(r"gpt-\d+(\.\d+)?", m["id"])]
        if plain:
            return _newest(plain)
        bad = ("mini", "nano", "pro", "audio", "realtime", "transcribe", "tts", "image", "search", "codex",
               "instruct", "embedding", "oss", "preview", "turbo", "chat")
        rest = [m for m in gpt if not any(b in m["id"] for b in bad)]
        return _newest(rest, key_ver=False) if rest else (_newest(gpt, key_ver=False) if gpt else "")
    if kind == "anthropic":
        sonnet = [m for m in ms if "sonnet" in m["id"]]
        claude = [m for m in ms if m["id"].startswith("claude")]
        pool = sonnet or claude
        if not pool:
            return ""
        return max(pool, key=lambda m: (m.get("created") or 0, _ver(m["id"])))["id"]
    if kind == "gemini":
        skip = ("tts", "image", "embedding", "aqa", "vision", "live", "audio", "robotics", "computer")
        g = [m for m in ms if m["id"].startswith("gemini-") and not any(s in m["id"] for s in skip)]
        for pattern in (r"gemini-\d+(\.\d+)?-pro", r"gemini-\d+(\.\d+)?-pro-preview.*",
                        r"gemini-\d+(\.\d+)?-flash"):
            hit = [m for m in g if re.fullmatch(pattern, m["id"])]
            if hit:
                return _newest(hit)
        return _newest(g) if g else ""
    texts = [m for m in ms if "embed" not in m["id"].lower()]
    return (texts or ms)[0]["id"]


def _kind(connector_file):
    name = os.path.splitext(os.path.basename(str(connector_file or "")))[0].lower()
    return name[5:] if name.startswith("doea_") else name


def _is_azure(base_url):
    return ".azure.com" in str(base_url or "").lower()


def _auto_model(mod, connector_file, key, cfg, old):
    """(model_id, note). model_id is "" when no model could be chosen (note = why)."""
    if not hasattr(mod, "list_models"):
        return "", "This connector cannot list models. Enter a model ID in the model column (Configure models...)."
    try:
        models = mod.list_models(api_key=key, config=cfg)
    except Exception as e:
        return "", ("Could not get the list of available models (%s: %s). Enter a model ID in the model "
                    "column (Configure models...)." % (type(e).__name__, e))
    pick = pick_model(_kind(connector_file), models)
    if not pick:
        return "", "The provider lists no suitable model. Enter a model ID in the model column (Configure models...)."
    if old:
        note = "Model '%s' is not available any more. Using '%s' instead." % (old, pick)
    else:
        note = "No model set: using the newest available model, %s." % pick
    return pick, note + " To use a specific model, enter its ID in the model column (Configure models...)."


def _test_once(mod, key, model, cfg, connector_file):
    try:
        try:
            res = mod.test_connection(api_key=key, model=model, config=cfg)
        except TypeError:
            res = mod.test_connection(api_key=key, model=model)
    except Exception as e:
        res = {"ok": 0, "error": "%s: %s" % (type(e).__name__, e)}
    out = _safe(res, connector_file, model)
    out["model"] = model
    return out


def test(connector_dir, connector_file, api_key, model, base_url=""):
    """Connection test. Result "model" is the model to use from now on; it differs
    from the table when the model was chosen automatically ("model_note" says why)."""
    model = str(model or "").strip()
    try:
        mod = _load_connector(connector_dir, connector_file)
    except Exception as e:
        return _safe({"ok": 0, "error": "%s: %s" % (type(e).__name__, e)}, connector_file, model)
    if "<" in str(base_url or ""):
        return _safe({"ok": 0, "error": "The base_url column still holds the example address (%s). Enter your "
                                        "endpoint in Configure models..." % base_url}, connector_file, model)
    cfg = {"base_url": base_url} if base_url else {}
    key = resolve_key(api_key)
    if model.lower() in ("", "auto"):
        if _is_azure(base_url):
            return _safe({"ok": 0, "error": "For Azure, enter your deployment name in the model column "
                                            "(Configure models...)."}, connector_file, model)
        pick, note = _auto_model(mod, connector_file, key, cfg, "")
        if not pick:
            return _safe({"ok": 0, "error": note}, connector_file, model)
        out = _test_once(mod, key, pick, cfg, connector_file)
        out["model_note"] = note
        return out
    out = _test_once(mod, key, model, cfg, connector_file)
    if not out["ok"] and model_missing(out["error"]) and not _is_azure(base_url):
        pick, note = _auto_model(mod, connector_file, key, cfg, model)
        if pick and pick != model:
            alt = _test_once(mod, key, pick, cfg, connector_file)
            if alt["ok"]:
                alt["model_note"] = note
                return alt
    return out


def call(connector_dir, connector_file, api_key, model, system, messages_json, flat_prompt,
         max_tokens=4000, json_mode=1, base_url="", max_retries=2):
    """Send one request with retries. Returns the _safe() dictionary."""
    try:
        mod = _load_connector(connector_dir, connector_file)
    except Exception as e:
        return _safe({"ok": 0, "error": "Could not load connector: %s" % e}, connector_file, model)
    try:
        messages = json.loads(messages_json) if messages_json else None
    except Exception:
        messages = None
    cfg = {"base_url": base_url} if base_url else {}
    key = resolve_key(api_key)
    out = None
    for attempt in range(int(max_retries) + 1):
        try:
            try:
                res = mod.send_request(api_key=key, model=model, prompt=flat_prompt, system=system,
                                       messages=messages, max_tokens=int(max_tokens),
                                       json_mode=bool(json_mode), config=cfg)
            except TypeError:
                # Report Chat style connector without the extended signature
                res = mod.send_request(api_key=key, model=model, prompt=flat_prompt)
        except Exception as e:
            res = {"ok": 0, "error": "%s: %s" % (type(e).__name__, e)}
        out = _safe(res, connector_file, model)
        out["attempts"] = attempt + 1
        if out["ok"] or not out["retryable"]:
            break
        time.sleep(2 * (2 ** attempt))  # 2 s, 4 s
    return out


# ---------------------------------------------------------------------------
# background requests: JMP stays responsive while the model answers
#
# JSL starts a job, then polls it every few hundred milliseconds with Wait()
# in between, which lets JMP repaint, update the "waiting" text and react to
# the Cancel button. A cancelled job is forgotten; its thread finishes on its
# own (an HTTP request cannot be aborted safely) and its result is dropped.
# ---------------------------------------------------------------------------

import threading
import uuid

_JOBS = {}
_JOBS_LOCK = threading.Lock()


def _run_job(job_id, fn, kwargs):
    try:
        res = fn(**kwargs)
    except Exception as e:
        res = _safe({"ok": 0, "error": "%s: %s" % (type(e).__name__, e)}, "", "")
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job["result"] = res
            job["done"] = 1


def start(kind, args_json):
    """kind: 'call' | 'test' | 'jmp'. args_json: keyword arguments as JSON.
    Returns the job id (str)."""
    fn = {"call": call, "test": test, "jmp": jmp_query}[kind]
    args = json.loads(args_json) if args_json else {}
    job_id = uuid.uuid4().hex[:12]
    with _JOBS_LOCK:
        _JOBS[job_id] = {"done": 0, "result": None, "t0": time.time()}
    t = threading.Thread(target=_run_job, args=(job_id, fn, args), daemon=True)
    t.start()
    return job_id


def poll(job_id):
    """{'done': 0/1, 'elapsed': seconds, 'result': dict ({} while running)}"""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return {"done": 1, "elapsed": 0,
                    "result": _safe({"ok": 0, "error": "request not found (cancelled?)"}, "", "")}
        out = {"done": int(job["done"]), "elapsed": int(time.time() - job["t0"]),
               "result": job["result"] if job["done"] else {}}
        if job["done"]:
            _JOBS.pop(job_id, None)
    return out


def cancel(job_id):
    with _JOBS_LOCK:
        _JOBS.pop(job_id, None)
    return 1


# ---------------------------------------------------------------------------
# JMP-provided model over plain HTTPS (same endpoint and body as the JSL
# New HTTP Request route). Used in the background; if Python cannot reach the
# server (proxy / certificates), transport_error=1 tells JSL to fall back to
# its own blocking New HTTP Request.
# ---------------------------------------------------------------------------

def _post_json(url, body, timeout):
    import urllib.request
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("content-type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def jmp_query(session_url, query_url, session_id, prompt, timeout=240):
    out = {"ok": 0, "text": "", "error": "", "session_id": str(session_id or ""),
           "transport_error": 0, "status": "", "provider": "CustomGPT", "model": "JMP CustomGPT LLM",
           "input_tokens": 0, "output_tokens": 0, "retryable": 0, "attempts": 1}
    try:
        sid = out["session_id"]
        if not sid:
            r = _post_json(session_url, {"name": "submit_query"}, 60)
            if r.get("status") != "success":
                d = r.get("data") or {}
                out["error"] = "Could not open a session with the JMP model: %s %s" % (d.get("code", ""),
                                                                                      d.get("message", ""))
                return out
            sid = str((r.get("data") or {}).get("session_id", ""))
            out["session_id"] = sid
        r = _post_json(query_url + sid, {"response_source": "default", "prompt": prompt}, timeout)
        text = (r.get("data") or {}).get("openai_response") or ""
        if isinstance(text, str) and text.strip():
            out["ok"] = 1
            out["text"] = text
        else:
            out["error"] = "The JMP model returned no answer: %s" % ((r.get("data") or {}).get("message", ""))
            out["session_id"] = ""
    except Exception as e:
        out["transport_error"] = 1
        out["error"] = "%s: %s" % (type(e).__name__, e)
    return out
