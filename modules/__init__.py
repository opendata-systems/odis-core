"""Only add trusted, reviewed functions here. Modules execute in process."""
import json


def stats(text):
    return json.dumps({'words': len(text.split()), 'characters': len(text)})


REGISTRY = {'stats': stats}
