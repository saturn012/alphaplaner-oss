"""Start a throwaway demo server in a background thread (used by browser tests and screenshots)."""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from werkzeug.serving import make_server

from alphaplaner.config import ROOT, load_actors, load_settings
from alphaplaner.demo import write_demo
from alphaplaner.server import create_app

OWNER_TOKEN = 'demo-owner-token'
TOKENS = {'ALPHAPLANER_OWNER_TOKEN': OWNER_TOKEN, 'ALPHAPLANER_AGENT_TOKEN': 'demo-agent-token',
          'ALPHAPLANER_GROK_TOKEN': 'demo-grok-token'}


class DemoServer:
    def __init__(self, port=0):
        os.environ.update(TOKENS)
        self.dir = tempfile.TemporaryDirectory()
        state_path = Path(self.dir.name) / 'state.json'
        self.settings = load_settings(state_path=state_path, actors=load_actors(ROOT / 'demo' / 'actors.json'),
                                      xai_mock=True, xai_api_key='')
        write_demo(state_path, self.settings)
        self.server = make_server('127.0.0.1', port, create_app(self.settings), threaded=True)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.dir.cleanup()
