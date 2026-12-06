"""
doea_anthropic.py - Anthropic (Claude) connector for DOE Analyzer

Contract: see doea_openai.py. Package: anthropic
Do not name this file anthropic.py (it would shadow the package).
"""
import re
from anthropic import Anthropic
from doea_common import result, get, chat_messages

PROVIDER = "anthropic"


def test_connection(api_key, model, config=None):
    return send_request(api_key, model, "Reply with only: OK",
                        system="You are a connection test. Reply with only OK.", max_tokens=16, config=config)


def _epoch(value):
    """created_at from the API: datetime or ISO text -> seconds (0 if unknown)."""
    if value is None:
        return 0
    if hasattr(value, "timestamp"):
        return int(value.timestamp())
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def list_models(api_key, config=None):
    """[{id, created}] - used to pick a model when none is set or it was retired."""
    client = _client(api_key, config or {})
    return [{"id": str(get(m, "id", "")), "created": _epoch(get(m, "created_at", None))}
            for m in client.models.list(limit=100)]


def _client(api_key, cfg):
    """Anthropic API, a company gateway, or Claude in Microsoft Foundry (Azure).
    Foundry: base_url = https://<resource>.services.ai.azure.com/anthropic and
    model = the Foundry deployment name. Foundry expects the key in the
    api-key / x-api-key header, which the SDK's AnthropicFoundry client sends."""
    base = (cfg.get("base_url") or "").strip()
    if not base:
        return Anthropic(api_key=api_key, timeout=180)
    if ".services.ai.azure.com" in base.lower():
        i = base.lower().find("/anthropic")
        if i >= 0:
            base = base[:i + len("/anthropic")]  # accept the full target URI .../anthropic/v1/messages
        else:
            base = re.sub(r"/+$", "", base) + "/anthropic"
        try:
            from anthropic import AnthropicFoundry
        except ImportError:
            raise RuntimeError("Claude in Azure needs a newer Python package 'anthropic' (0.75 or later, with "
                               "AnthropicFoundry). Update it in JMP: Python Submit(\"from jmputils import jpip; "
                               "jpip('install', 'anthropic==2.14.0')\")")
        return AnthropicFoundry(api_key=api_key, base_url=base, timeout=180)
    return Anthropic(api_key=api_key, base_url=base, timeout=180)  # company gateway / proxy


def send_request(api_key, model, prompt, system=None, messages=None, max_tokens=4000,
                 json_mode=False, config=None):
    try:
        client = _client(api_key, config or {})
        args = {"model": model, "max_tokens": max(int(max_tokens), 16),
                "messages": chat_messages(prompt, messages)}
        sys_text = system or ""
        if json_mode:
            sys_text += "\n\nReturn only one JSON object. No prose, no code fences."
        if sys_text.strip():
            if len(sys_text) > 3000:
                # prompt caching: the system prompt is identical every turn, so the
                # model does not have to re-read it (faster first token, lower cost)
                args["system"] = [{"type": "text", "text": sys_text, "cache_control": {"type": "ephemeral"}}]
            else:
                args["system"] = sys_text
        try:
            resp = client.messages.create(**args)
        except Exception as e:
            # a gateway without prompt caching: retry once with a plain system prompt
            if isinstance(args.get("system"), list) and "cache" in str(e).lower():
                args["system"] = sys_text
                resp = client.messages.create(**args)
            else:
                raise
        text = "\n".join(get(b, "text") for b in (get(resp, "content", []) or [])
                         if get(b, "type") == "text" and get(b, "text"))
        usage = get(resp, "usage", None)
        status = get(resp, "stop_reason")
        out = result(PROVIDER, model, ok=1, text=text, status=status, response_id=get(resp, "id"),
                     usage={"input_tokens": get(usage, "input_tokens", 0),
                            "output_tokens": get(usage, "output_tokens", 0)})
        if status == "max_tokens":
            out["error"] = "answer was cut at max_tokens"
        return out
    except Exception as e:
        msg = "%s: %s" % (type(e).__name__, e)
        if "services.ai.azure.com" in str((config or {}).get("base_url", "")).lower():
            low = msg.lower()
            if "404" in low or "not found" in low:
                msg += "\nAzure: 'model' must be your Foundry DEPLOYMENT NAME, base_url must end with /anthropic."
            elif "401" in low or "403" in low or "unauthorized" in low:
                msg += "\nAzure: check the API key of the Foundry resource."
        return result(PROVIDER, model, error=msg)
