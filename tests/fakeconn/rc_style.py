calls = {"n": 0}
def test_connection(api_key, model):
    return {"ok": 1, "text": "OK"}
def send_request(api_key, model, prompt):   # old Report Chat signature
    calls["n"] += 1
    if calls["n"] == 1:
        return {"ok": 0, "error": "Error code: 429 rate limit"}
    return {"ok": 1, "text": '{"message":"hi","question":{"text":"Industry?"}}', "usage": {"input_tokens": 5}}
