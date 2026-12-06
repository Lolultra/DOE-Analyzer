class _R:
    def __init__(s, **kw): s.__dict__.update(kw)
class _Models:
    def list(self):
        return [_R(id=i, created=n) for n, i in enumerate(
            ["gpt-4o", "gpt-5.5", "gpt-5.6", "gpt-5.6-mini", "text-embedding-3-large"])]
class _Responses:
    def create(self, **args):
        if args["model"] == "retired-model":
            raise Exception("NotFoundError: Error code: 404 - The model `retired-model` does not exist")
        _USED.append(args["model"])
        assert isinstance(args["input"], list) and args["input"][0]["role"] == "user"
        if "text" in args: raise Exception("Unsupported parameter: text.format json")
        return _R(output_text='{"message":"ok"}', status="completed", id="r1", usage=_R(input_tokens=3, output_tokens=4))
_USED = []
class OpenAI:
    def __init__(self, **kw): self.responses = _Responses(); self.models = _Models()
