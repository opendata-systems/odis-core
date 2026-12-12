"""Loopback Ollama adapter. No automatic retries or remote fallback."""
import base64
import http.client
import json


def check_model(model):
    if (not model or len(model) > 128 or any(c.isspace() for c in model)
            or model.lower().endswith((':cloud', '-cloud'))):
        raise ValueError('Choose an installed local model name of 1–128 characters')


def generate(model, prompt, *, image=None):
    check_model(model)
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=90)
    try:
        request = dict(model=model, prompt=prompt, stream=False)
        if image is not None:
            request['images'] = [base64.b64encode(image).decode('ascii')]
        payload = json.dumps(request)
        conn.request('POST', '/api/generate', payload, {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Ollama HTTP {response.status}. Check the installed model name.')
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Ollama response exceeds 4 MB")
        data = json.loads(raw)
        if (not isinstance(data, dict) or 'error' in data or data.get('done') is not True
                or data.get('done_reason', 'stop') != 'stop'
                or not isinstance(data.get('response'), str) or not data['response'].strip()):
            raise ValueError('Unexpected Ollama response')
        try:
            data['response'].encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError('Invalid text in Ollama response') from None
        return data['response']
    finally:
        conn.close()
