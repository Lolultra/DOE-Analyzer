import time
def test_connection(api_key, model, config=None):
    return {"ok": 1, "text": "OK"}
def send_request(api_key, model, prompt, system=None, messages=None, max_tokens=4000, json_mode=False, config=None):
    time.sleep(float(model))  # model = seconds to wait
    return {"ok": 1, "text": '{"message":"done","question":{"text":"next?"}}'}
