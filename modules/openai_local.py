"""Fixed-loopback adapter for local OpenAI-compatible model servers."""
import base64
import http.client
import json

from modules.ollama import check_model


def generate(model, prompt, *, image=None):
    check_model(model)
    conn = http.client.HTTPConnection('127.0.0.1', 8080, timeout=90)
    try:
        content = prompt
        if image is not None:
            encoded = base64.b64encode(image).decode('ascii')
            content = [
                {'type': 'text', 'text': prompt},
                {'type': 'image_url', 'image_url': {
                    'url': f'data:image/png;base64,{encoded}'}}]
        request = {
            'model': model,
            'messages': [{'role': 'user', 'content': content}],
            'stream': False,
        }
        conn.request('POST', '/v1/chat/completions', json.dumps(request),
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Local OpenAI HTTP {response.status}. Check the model and server.')
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError('Local OpenAI response exceeds 4 MB')
        data = json.loads(raw)
        choices = data.get('choices') if isinstance(data, dict) and 'error' not in data else None
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError('Unexpected local OpenAI response')
        choice = choices[0]
        message = choice.get('message') if isinstance(choice, dict) else None
        answer = message.get('content') if isinstance(message, dict) else None
        if (choice.get('finish_reason') != 'stop' or not isinstance(answer, str)
                or not answer.strip()):
            raise ValueError('Unexpected local OpenAI response')
        try:
            answer.encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError('Invalid text in local OpenAI response') from None
        return answer
    finally:
        conn.close()
