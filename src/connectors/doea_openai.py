"""
doea_openai.py - OpenAI connector for DOE Analyzer (Responses API)

Contract (same as LLM Report Chat, extended):
    test_connection(api_key, model, config=None)
    send_request(api_key, model, prompt, system=None, messages=None,
                 max_tokens=4000, json_mode=False, config=None)
Package: openai
"""
from openai import OpenAI
from doea_common import result, get, chat_messages

PROVIDER = "openai"


def test_connection(api_key, model, config=None):
    # reasoning models spend output tokens on thinking first: 16 tokens can end
    # with an empty answer, so the test allows more (it still answers "OK")
    return send_request(api_key, model, "Reply with only: OK",
                        system="You are a connection test. Reply with only OK.", max_tokens=2048,
                        config=config)


def _make_client(api_key, cfg):
    # Azure OpenAI works with this client too: base_url
    # https://<resource>.openai.azure.com/openai/v1/ and model = deployment name
    kwargs = {"api_key": api_key, "timeout": 180}
    if cfg.get("base_url"):
        kwargs["base_url"] = cfg["base_url"]
    return OpenAI(**kwargs)


def list_models(api_key, config=None):
    """[{id, created}] - used to pick a model when none is set or it was retired."""
    client = _make_client(api_key, config or {})
    return [{"id": str(get(m, "id", "")), "created": int(get(m, "created", 0) or 0)}
            for m in client.models.list()]


def _text(resp):
    t = get(resp, "output_text", "")
    if t:
        return t
    parts = []
    for item in get(resp, "output", []) or []:
        for block in get(item, "content", []) or []:
            if get(block, "type") == "output_text" and get(block, "text"):
                parts.append(get(block, "text"))
    return "\n".join(parts)


def send_request(api_key, model, prompt, system=None, messages=None, max_tokens=4000,
                 json_mode=False, config=None):
    try:
        client = _make_client(api_key, config or {})
        args = {"model": model, "input": chat_messages(prompt, messages),
                "max_output_tokens": max(int(max_tokens), 16)}
        if system:
            args["instructions"] = system
        if json_mode:
            args["text"] = {"format": {"type": "json_object"}}
        try:
            resp = client.responses.create(**args)
        except Exception as e:
            # some models reject JSON mode; retry once without it
            if json_mode and ("format" in str(e).lower() or "json" in str(e).lower()):
                args.pop("text", None)
                resp = client.responses.create(**args)
            else:
                raise
        usage = get(resp, "usage", None)
        return result(PROVIDER, model, ok=1, text=_text(resp), status=get(resp, "status"),
                      response_id=get(resp, "id"),
                      usage={"input_tokens": get(usage, "input_tokens", 0),
                             "output_tokens": get(usage, "output_tokens", 0)})
    except Exception as e:
        return result(PROVIDER, model, error="%s: %s" % (type(e).__name__, e))
