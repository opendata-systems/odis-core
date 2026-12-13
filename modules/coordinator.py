"""Sequential local execution. No persistent queue or response chaining."""
import json
import sys

from modules import plans
from modules import adapters


class Cancelled(Exception):
    pass


def execute(db, key, digest, generate, record, save_response):
    adapter, model, prompt, current = plans.load(db, key)
    if current != digest:
        raise PermissionError('Approval does not match the current request')
    answer = generate(adapter, model, prompt)
    if record:
        db.execute('''INSERT INTO runs(plan_id,model,response,adapter)
                      VALUES (?,?,?,?)''',
                   (key, model, answer if save_response else None, adapter))
    return answer


def sequence(db, ids, generate, record, save_response):
    if not 1 <= len(ids) <= 8 or len(set(ids)) != len(ids):
        raise ValueError('Choose 1–8 distinct plan IDs')
    # Catch stale or missing plans before sending anything.
    for key in ids:
        adapter, model, _, _ = plans.load(db, key)
        adapters.check(adapter, model)
    try:
        for index, key in enumerate(ids, 1):
            adapter, model, prompt, digest = plans.load(db, key)
            print(f'Step {index}/{len(ids)}', file=sys.stderr)
            print(plans.preview(key, adapter, model, prompt, digest, ascii_only=True), file=sys.stderr)
            print('Paste SHA-256 to send, or press Enter to stop: ', end='',
                  file=sys.stderr, flush=True)
            approval = input().strip()
            if not approval:
                raise Cancelled
            if approval != digest:
                raise PermissionError('Approval does not match the preview')
            answer = execute(db, key, digest, generate, record, save_response)
            # Keep completed work even if a later request fails or is cancelled.
            db.execute("INSERT INTO audit(action,result) VALUES ('run','ok')")
            db.commit()
            print(json.dumps({'plan': key, 'response': answer}), flush=True)
    except (EOFError, KeyboardInterrupt):
        raise Cancelled from None
