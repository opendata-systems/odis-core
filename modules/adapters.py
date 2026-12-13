"""Explicit registry of fixed-loopback model adapters."""
from modules import ollama, openai_local

NAMES = ('ollama', 'openai-local')


def check(adapter, model):
    if adapter not in NAMES:
        raise ValueError('Choose a supported local adapter')
    ollama.check_model(model)


def generate(adapter, model, prompt, *, image=None):
    check(adapter, model)
    if adapter == 'ollama':
        return ollama.generate(model, prompt, image=image)
    if image is not None:
        raise ValueError('The openai-local adapter supports text only')
    return openai_local.generate(model, prompt)
