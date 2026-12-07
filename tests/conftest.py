import json
import os
from pathlib import Path

import pytest

from alphaplaner import plan
from alphaplaner.config import ROOT, load_actors, load_settings
from alphaplaner.demo import build_demo
from alphaplaner.server import create_app
from alphaplaner.store import atomic_write

TOKENS = {'ALPHAPLANER_OWNER_TOKEN': 'owner-test-token', 'ALPHAPLANER_AGENT_TOKEN': 'agent-test-token',
          'ALPHAPLANER_GROK_TOKEN': 'grok-test-token'}


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    for key in ('XAI_API_KEY', 'XAI_MOCK', 'ALPHAPLANER_INSECURE_NO_AUTH', 'ALPHAPLANER_AUTO_ACCEPT_RISKS'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('ALPHAPLANER_ENV_FILE', '/nonexistent/.env')
    for key, value in TOKENS.items():
        monkeypatch.setenv(key, value)
    return TOKENS


@pytest.fixture
def settings(tmp_path):
    return load_settings(state_path=tmp_path / 'state.json', actors=load_actors(ROOT / 'demo' / 'actors.json'))


@pytest.fixture
def state(settings):
    return build_demo(settings)


@pytest.fixture
def actors(settings):
    return {item.id: item for item in settings.actors}


@pytest.fixture
def make_client(settings, state):
    def make(transport=None, **overrides):
        for key, value in overrides.items():
            setattr(settings, key, value)
        atomic_write(settings.state_path, state)
        app = create_app(settings, transport=transport)
        app.testing = True
        return app.test_client()
    return make


@pytest.fixture
def client(make_client):
    return make_client()

