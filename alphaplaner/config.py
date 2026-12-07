"""Settings, actors and tokens.

Everything comes from environment variables (optionally from a local ``.env``
file) plus an ``actors.json`` file that lists who may use the plan. Tokens are
never stored in ``actors.json``: each actor names the environment variable that
holds its token.
"""
from __future__ import annotations

import hmac
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROLES = ('owner', 'agent', 'planner')
ACTOR_ID_RE = re.compile(r'^[a-z][a-z0-9_-]{0,31}$')


def load_dotenv(path=None):
    """Read KEY=VALUE lines from ``.env`` into os.environ without overriding real env vars."""
    target = Path(path) if path else ROOT / '.env'
    if not target.is_file():
        return
    for line in target.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Actor:
    id: str
    name: str
    kind: str              # 'human' or 'agent'
    role: str              # 'owner', 'agent' or 'planner'
    token_env: str
    description: str = ''

    def public(self):
        return {'id': self.id, 'name': self.name, 'kind': self.kind, 'role': self.role,
                'description': self.description}


@dataclass
class Settings:
    state_path: Path
    actors_path: Path
    host: str = '127.0.0.1'
    port: int = 8741
    insecure_no_auth: bool = False
    wip_limit: int = 2
    auto_accept_risks: tuple = ()
    grok_actor: str = 'grok'
    xai_api_key: str = ''
    xai_model: str = 'grok-4.7'
    xai_base_url: str = 'https://api.x.ai/v1'
    xai_mock: bool = False
    actors: list = field(default_factory=list)

    def actor(self, actor_id):
        return next((item for item in self.actors if item.id == actor_id), None)

    def owners(self):
        return [item for item in self.actors if item.role == 'owner']

    def actor_for_token(self, token):
        """Actor whose token matches (constant-time compare), or None."""
        if not token:
            return None
        found = []
        for item in self.actors:
            expected = os.environ.get(item.token_env, '')
            if expected and hmac.compare_digest(expected.encode(), token.encode()):
                found.append(item)
        return found[0] if len(found) == 1 else None


def load_actors(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    items = data.get('actors') if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError(f'{path}: "actors" must be a non-empty list')
    actors, seen = [], set()
    for raw in items:
        actor = Actor(id=str(raw.get('id', '')), name=str(raw.get('name') or raw.get('id', '')),
                      kind=str(raw.get('kind', 'agent')), role=str(raw.get('role', '')),
                      token_env=str(raw.get('token_env', '')), description=str(raw.get('description', '')))
        if not ACTOR_ID_RE.fullmatch(actor.id) or actor.id in seen or actor.id == 'any':
            raise ValueError(f'{path}: bad or duplicate actor id {actor.id!r}')
        if actor.role not in ROLES or actor.kind not in ('human', 'agent'):
            raise ValueError(f'{path}: actor {actor.id}: role must be one of {ROLES}, kind human|agent')
        if actor.role == 'owner' and actor.kind != 'human':
            raise ValueError(f'{path}: actor {actor.id}: only a human can be an owner')
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{2,63}', actor.token_env):
            raise ValueError(f'{path}: actor {actor.id}: token_env must be an env variable name')
        seen.add(actor.id)
        actors.append(actor)
    if not any(item.role == 'owner' for item in actors):
        raise ValueError(f'{path}: at least one human owner is required')
    return actors


def _flag(name, default='0'):
    return os.environ.get(name, default).strip().lower() in ('1', 'true', 'yes', 'on')


def load_settings(**overrides):
    load_dotenv(os.environ.get('ALPHAPLANER_ENV_FILE') or None)
    actors_path = Path(os.environ.get('ALPHAPLANER_ACTORS') or ROOT / 'actors.json')
    if not actors_path.is_file():
        actors_path = ROOT / 'demo' / 'actors.json'
    risks = tuple(item.strip() for item in os.environ.get('ALPHAPLANER_AUTO_ACCEPT_RISKS', '').split(',')
                  if item.strip() in ('L0', 'L1'))
    settings = Settings(
        state_path=Path(os.environ.get('ALPHAPLANER_STATE_PATH') or ROOT / 'data' / 'state.json'),
        actors_path=actors_path,
        host=os.environ.get('ALPHAPLANER_HOST', '127.0.0.1'),
        port=int(os.environ.get('ALPHAPLANER_PORT', '8741')),
        insecure_no_auth=_flag('ALPHAPLANER_INSECURE_NO_AUTH'),
        wip_limit=int(os.environ.get('ALPHAPLANER_WIP_LIMIT', '2')),
        auto_accept_risks=risks,
        grok_actor=os.environ.get('ALPHAPLANER_GROK_ACTOR', 'grok'),
        xai_api_key=os.environ.get('XAI_API_KEY', ''),
        xai_model=os.environ.get('XAI_MODEL', 'grok-4.7'),
        xai_base_url=os.environ.get('XAI_BASE_URL', 'https://api.x.ai/v1').rstrip('/'),
        xai_mock=_flag('XAI_MOCK'),
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    if not settings.actors:
        settings.actors = load_actors(settings.actors_path)
    return settings
