"""Explicit registry of fixed-loopback model adapters."""
from modules import ollama, openai_local

SPECS = {
    'ollama': {
        'text': True,
        'vision': True,
        'transport': 'ollama-generate',
        'host': '127.0.0.1',
        'port': 11434,
        'path': '/api/generate',
    },
    'openai-local': {
        'text': True,
        'vision': False,
        'transport': 'openai-chat-completions',
        'host': '127.0.0.1',
        'port': 8080,
        'path': '/v1/chat/completions',
    },
}
NAMES = tuple(SPECS)


def describe():
    """Return fixed public capabilities without probing local services."""
    return [{'name': name, **SPECS[name]} for name in NAMES]


def supports(adapter, modality):
    if adapter not in SPECS:
        raise ValueError('Choose a supported local adapter')
    if modality not in ('text', 'vision'):
        raise ValueError('Choose text or vision capability')
    return SPECS[adapter][modality]


def check(adapter, model):
    supports(adapter, 'text')
    ollama.check_model(model)


def generate(adapter, model, prompt, *, image=None):
    check(adapter, model)
    if adapter == 'ollama':
        return ollama.generate(model, prompt, image=image)
    if image is not None and not supports(adapter, 'vision'):
        raise ValueError('The openai-local adapter supports text only')
    return openai_local.generate(model, prompt)
