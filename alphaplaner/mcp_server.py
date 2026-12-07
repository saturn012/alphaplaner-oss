"""MCP server (Streamable HTTP) over the AlphaPlaner HTTP API.

Each MCP client connects with its own token (``Authorization: Bearer <token>``).
The token is checked here and forwarded to the API, so the API applies the
actor's role: an ``agent`` can take and submit work; a ``planner`` such as Grok
can read, comment and propose, and gets 403 if it tries to take, close or
delete anything.

Settings: ``ALPHAPLANER_URL`` (API, default http://127.0.0.1:8741),
``ALPHAPLANER_MCP_HOST`` (default 127.0.0.1), ``ALPHAPLANER_MCP_PORT`` (8755),
``ALPHAPLANER_MCP_PATH`` (/mcp), ``ALPHAPLANER_MCP_HOSTS`` (allowed Host
headers, comma separated; protects against DNS rebinding).
"""
from __future__ import annotations

import json
import os

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from . import cli
from .config import load_settings

HOST = os.environ.get('ALPHAPLANER_MCP_HOST', '127.0.0.1')
PORT = int(os.environ.get('ALPHAPLANER_MCP_PORT', '8755'))
PATH = os.environ.get('ALPHAPLANER_MCP_PATH', '/mcp')

server = MCPServer(
    name='alphaplaner',
    instructions=(
        'A shared plan for a human owner and AI agents. Agents: read the queue, take a task with a short plan, '
        'leave a handoff note for the next session, ask the owner when blocked, submit with a line '
        '"Evidence: <file, commit, test command or link>". Planners: read the plan, comment, and propose '
        'changes; the owner accepts or rejects every proposed line. Only the owner closes tasks.'),
)


def bearer(value):
    """Token from an Authorization header: ``Bearer <token>`` or the bare token."""
    value = (value or '').strip()
    return value[7:].strip() if value[:7].lower() == 'bearer ' else value


def _token(ctx):
    headers = ctx.headers or {}
    return bearer(headers.get('authorization', '') if hasattr(headers, 'get') else '')


def _call(ctx, method, path, data=None):
    try:
        result = cli.api(method, path, data, token=_token(ctx))
    except cli.ApiError as error:
        raise ToolError(str(error)) from error
    return json.dumps(result, ensure_ascii=False)


@server.tool()
def whoami(ctx: Context) -> str:
    """Your actor id, role and what you are allowed to do."""
    return _call(ctx, 'GET', '/api/me')


@server.tool()
def read_plan(ctx: Context) -> str:
    """The whole plan: projects, tasks with status, deadlines, dependencies and who proposed/accepted them."""
    state = json.loads(_call(ctx, 'GET', '/api/state'))
    keep = ('projects', 'tasks', 'proposals', 'actors', 'me')
    return json.dumps({key: state.get(key) for key in keep}, ensure_ascii=False)


@server.tool()
def my_queue(ctx: Context) -> str:
    """Tasks open to you right now (dependencies done), earliest deadline first."""
    return _call(ctx, 'GET', '/api/queue')


@server.tool()
def show_task(task: str, ctx: Context) -> str:
    """One task with comments, the last handoff note and what it waits for."""
    return _call(ctx, 'GET', f'/api/tasks/{task}')


@server.tool()
def comment_task(task: str, text: str, ctx: Context) -> str:
    """Leave a comment on a task (any role)."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/comment', {'text': text})


@server.tool()
def propose_changes(items: list[dict], ctx: Context, summary: str = '', goal: str = '',
                    risks: list[str] | None = None, questions: list[str] | None = None) -> str:
    """Propose changes; nothing changes until the owner accepts each line.

    Each item: {"action": "create", "project": "<project id>", "title": "...", "deadline": "YYYY-MM-DD",
    "depends_on": ["WEB-2" or "i1"], "risk": "L0|L1|L2", "who": "<agent id>|any|null", "reason": "..."}
    or {"action": "reschedule", "task": "WEB-2", "deadline": "YYYY-MM-DD", "reason": "..."}
    or {"action": "comment", "task": "WEB-2", "text": "..."}.
    """
    return _call(ctx, 'POST', '/api/proposals', {'items': items, 'summary': summary, 'goal': goal,
                                                 'risks': risks or [], 'questions': questions or [], 'via': 'mcp'})


@server.tool()
def take_task(task: str, plan: str, ctx: Context) -> str:
    """Take a task from your queue with a short plan (agents only)."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/take', {'plan': plan})


@server.tool()
def handoff(task: str, text: str, ctx: Context) -> str:
    """Note for the next session: what is done, what is next, where things are (agents only)."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/handoff', {'text': text})


@server.tool()
def ask_owner(task: str, question: str, ctx: Context) -> str:
    """Ask the owner a question; the task waits for the answer (agents only)."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/ask', {'text': question})


@server.tool()
def submit_task(task: str, result: str, ctx: Context) -> str:
    """Hand in the result for the owner's review. Must contain a line "Evidence: ..." (agents only)."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/submit', {'text': result})


@server.tool()
def release_task(task: str, ctx: Context) -> str:
    """Give a task you took back to the queue."""
    return _call(ctx, 'POST', f'/api/tasks/{task}/release', {})


class BearerTokenMiddleware:
    """Reject HTTP requests whose bearer token is not a known actor token."""

    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        headers = {key.decode('latin-1').lower(): value.decode('latin-1') for key, value in scope.get('headers') or []}
        token = bearer(headers.get('authorization', ''))
        if not token or self.settings.actor_for_token(token) is None:
            await JSONResponse({'error': 'unauthorized'}, status_code=401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def security_settings(hosts=None):
    if hosts is None:
        env = os.environ.get('ALPHAPLANER_MCP_HOSTS', '')
        hosts = [item.strip() for item in env.split(',') if item.strip()] or [f'127.0.0.1:{PORT}', f'localhost:{PORT}']
    return TransportSecuritySettings(allowed_hosts=list(hosts), allowed_origins=[])


def build_app(settings=None, transport_security=None):
    app = server.streamable_http_app(streamable_http_path=PATH,
                                     transport_security=transport_security or security_settings())
    return BearerTokenMiddleware(app, settings or load_settings())


def main():
    settings = load_settings()
    if not any(os.environ.get(actor.token_env) for actor in settings.actors):
        raise SystemExit('No actor token is set: the MCP server will not start without authentication.')
    uvicorn.run(build_app(settings), host=HOST, port=PORT, log_level='info')


if __name__ == '__main__':
    main()
