import json
from pathlib import Path

from alphaplaner import plan


def auth(name):
    return {'Authorization': 'Bearer ' + {'owner': 'owner-test-token', 'coder': 'agent-test-token',
                                          'grok': 'grok-test-token'}[name]}


def saved(settings):
    return plan.normalize(json.loads(Path(settings.state_path).read_text()))
