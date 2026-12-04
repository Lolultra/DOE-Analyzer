"""Shared helpers for DOE Analyzer connectors (not a connector itself)."""


def result(provider, model, ok=0, text="", status="", response_id="", usage=None, error=""):
    return {"ok": 1 if ok else 0, "provider": provider, "model": model, "text": text or "",
            "status": status or "", "response_id": response_id or "", "usage": usage or {},
            "error": error or "", "raw": {}}


def get(obj, name, default=""):
    try:
        v = getattr(obj, name, default)
        return default if v is None else v
    except Exception:
        return default


def chat_messages(prompt, messages):
    """Return a user/assistant list that starts with a user turn and alternates."""
    if not messages:
        return [{"role": "user", "content": prompt}]
    out = []
    for m in messages:
        role = "assistant" if m.get("role") in ("assistant", "model") else "user"
        content = str(m.get("content", ""))
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out or [{"role": "user", "content": prompt}]
