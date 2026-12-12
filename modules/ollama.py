"""Loopback Ollama adapter. No automatic retries or remote fallback."""
import http.client
import json


def generate(model, prompt):
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=90)
    try:
        payload = json.dumps(dict(model=model, prompt=prompt, stream=False))
        conn.request('POST', '/api/generate', payload, {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Ollama HTTP {response.status}. Check the installed model name.')
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Ollama response exceeds 4 MB")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get('response'), str):
            raise ValueError('Unexpected Ollama response')
        return data['response']
    finally:
        conn.close()
