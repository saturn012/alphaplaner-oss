import json

import pytest
from mcp.server.transport_security import TransportSecuritySettings
from starlette.testclient import TestClient

from alphaplaner import cli, mcp_server

INIT = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
        'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'tests', 'version': '1'}}}
HEADERS = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}


@pytest.fixture
def mcp(settings):
    security = TransportSecuritySettings(allowed_hosts=['testserver'], allowed_origins=[])
    with TestClient(mcp_server.build_app(settings, transport_security=security)) as client:
        yield client


def rpc(client, token, method, params, request_id=2, session=None):
    headers = dict(HEADERS, authorization=f'Bearer {token}')
    if session:
        headers['mcp-session-id'] = session
    return client.post('/mcp', json={'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params},
                       headers=headers)


def parse(response):
    text = response.text
    if 'data:' in text:
        text = [line[5:].strip() for line in text.splitlines() if line.startswith('data:')][-1]
    return json.loads(text)


def session_for(client, token):
    response = client.post('/mcp', json=INIT, headers=dict(HEADERS, authorization=f'Bearer {token}'))
    assert response.status_code == 200, response.text
    session = response.headers.get('mcp-session-id')
    client.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                headers=dict(HEADERS, authorization=f'Bearer {token}', **({'mcp-session-id': session} if session else {})))
    return session


def test_unknown_or_missing_token_is_401(mcp):
    assert mcp.post('/mcp', json=INIT, headers=HEADERS).status_code == 401
    assert mcp.post('/mcp', json=INIT, headers=dict(HEADERS, authorization='Bearer nope')).status_code == 401


def test_tools_are_listed(mcp, tokens):
    session = session_for(mcp, tokens['ALPHAPLANER_GROK_TOKEN'])
    tools = parse(rpc(mcp, tokens['ALPHAPLANER_GROK_TOKEN'], 'tools/list', {}, session=session))['result']['tools']
    names = {tool['name'] for tool in tools}
    assert {'read_plan', 'propose_changes', 'comment_task', 'take_task', 'submit_task'} <= names
    assert not names & {'accept_task', 'close_task', 'delete_task'}


def test_tool_forwards_the_callers_token(mcp, tokens, monkeypatch):
    calls = []

    def fake_api(method, path, data=None, token=None):
        calls.append((method, path, data, token))
        if path.endswith('/take'):
            raise cli.ApiError('403: role "planner" may not take', 403)
        return {'ok': True}

    monkeypatch.setattr(cli, 'api', fake_api)
    token = tokens['ALPHAPLANER_GROK_TOKEN']
    session = session_for(mcp, token)
    result = parse(rpc(mcp, token, 'tools/call', {'name': 'comment_task', 'arguments': {'task': 'LCH-1', 'text': 'hi'}},
                       session=session))['result']
    assert not result.get('isError')
    assert calls[-1] == ('POST', '/api/tasks/LCH-1/comment', {'text': 'hi'}, token)
    result = parse(rpc(mcp, token, 'tools/call', {'name': 'take_task', 'arguments': {'task': 'OPS-1', 'plan': 'x'}},
                       request_id=3, session=session))['result']
    assert result['isError'] and '403' in result['content'][0]['text']
