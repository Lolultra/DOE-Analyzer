"""
doea_gemini.py - Google Gemini connector for DOE Analyzer

Contract: see doea_openai.py. Package: google-genai
Do not name this file google.py or genai.py.
"""
from google import genai
from google.genai import types
from doea_common import result, get, chat_messages

PROVIDER = "gemini"


def test_connection(api_key, model, config=None):
    # thinking models use output tokens before answering: allow enough for "OK"
    return send_request(api_key, model, "Reply with only: OK",
                        system="You are a connection test. Reply with only OK.", max_tokens=2048,
                        config=config)


def list_models(api_key, config=None):
    """[{id, created}] of models that can generate text."""
    client = genai.Client(api_key=api_key)
    out = []
    for m in client.models.list():
        actions = get(m, "supported_actions", None) or []
        if actions and "generateContent" not in actions:
            continue
        out.append({"id": str(get(m, "name", "")).split("/")[-1], "created": 0})
    return out


def send_request(api_key, model, prompt, system=None, messages=None, max_tokens=4000,
                 json_mode=False, config=None):
    try:
        client = genai.Client(api_key=api_key)
        contents = []
        for m in chat_messages(prompt, messages):
            role = "model" if m["role"] == "assistant" else "user"
            contents.append(types.Content(role=role, parts=[types.Part(text=m["content"])]))
        cfg_args = {"max_output_tokens": max(int(max_tokens), 16)}
        if system:
            cfg_args["system_instruction"] = system
        if json_mode:
            cfg_args["response_mime_type"] = "application/json"
        resp = client.models.generate_content(model=model, contents=contents,
                                              config=types.GenerateContentConfig(**cfg_args))
        text = get(resp, "text", "") or ""
        usage = get(resp, "usage_metadata", None)
        status = ""
        cands = get(resp, "candidates", []) or []
        if cands:
            status = str(get(cands[0], "finish_reason", ""))
        return result(PROVIDER, model, ok=1, text=text, status=status, response_id=get(resp, "response_id"),
                      usage={"input_tokens": get(usage, "prompt_token_count", 0) or 0,
                             "output_tokens": get(usage, "candidates_token_count", 0) or 0})
    except Exception as e:
        return result(PROVIDER, model, error="%s: %s" % (type(e).__name__, e))
