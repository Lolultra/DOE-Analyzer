from . import types
class _R:
    def __init__(s, **kw): s.__dict__.update(kw)
class _Models:
    def list(self):
        return [_R(name="models/" + i, supported_actions=["generateContent"]) for i in
                ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-3-pro-preview")] + \
               [_R(name="models/text-embedding-004", supported_actions=["embedContent"])]
    def generate_content(self, model, contents, config):
        assert contents[0].role == "user"
        return _R(text='{"message":"ok"}', usage_metadata=_R(prompt_token_count=1, candidates_token_count=2), candidates=[_R(finish_reason="STOP")], response_id="g1")
class Client:
    def __init__(self, api_key): self.models = _Models()
