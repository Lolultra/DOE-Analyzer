class _R:
    def __init__(s, **kw): s.__dict__.update(kw)
LAST = {}
FAIL_CACHE = {"on": False}


class _List:
    def list(self, limit=20):
        import datetime
        d = lambda y: datetime.datetime(y, 1, 1, tzinfo=datetime.timezone.utc)
        return [_R(id="claude-opus-5-5", created_at=d(2026)), _R(id="claude-sonnet-5-5", created_at=d(2026)),
                _R(id="claude-sonnet-4-5", created_at=d(2025)), _R(id="claude-haiku-5-5", created_at=d(2026))]
class _M:
    def create(self, **args):
        if args["model"] == "claude-retired":
            raise Exception("NotFoundError: Error code: 404 - {'type': 'not_found_error', 'message': 'model: claude-retired'}")
        LAST.clear(); LAST.update(args)
        if FAIL_CACHE["on"] and isinstance(args.get("system"), list):
            raise Exception("400 invalid_request_error: cache_control is not supported")
        assert args["messages"][0]["role"] == "user" and "system" in args
        return _R(content=[_R(type="text", text='{"message":"ok"}')], stop_reason="end_turn", id="m1", usage=_R(input_tokens=1, output_tokens=2))
class Anthropic:
    def __init__(self, **kw): self.messages = _M(); self.models = _List()

class AnthropicFoundry(Anthropic):
    def __init__(self, **kw):
        self.kw = kw
        super().__init__(**kw)
