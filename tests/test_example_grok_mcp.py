import importlib.util
import json

from alphaplaner import mcp_server
from alphaplaner.config import ROOT
from tests.test_mcp import INIT, mcp, parse, rpc, session_for  # noqa: F401

spec = importlib.util.spec_from_file_location('grok_mcp', ROOT / 'examples' / 'grok_mcp.py')
example = importlib.util.module_from_spec(spec)
spec.loader.exec_module(example)


def test_request_follows_the_xai_remote_mcp_shape():
    body = example.build_request('hi', model='grok-test', server_url='https://plan.example.com/mcp', token='t0k')
    assert body['model'] == 'grok-test' and body['input'] == [{'role': 'user', 'content': 'hi'}]
    tool, = body['tools']
    assert tool['type'] == 'mcp' and tool['server_url'] == 'https://plan.example.com/mcp'
    assert tool['server_label'] == 'alphaplaner' and tool['authorization'] == 't0k'
    assert tool['allowed_tools'] == example.ALLOWED_TOOLS


def test_allowed_tools_are_read_take_and_report_only(mcp, tokens):  # noqa: F811
    token = tokens['ALPHAPLANER_AGENT_TOKEN']
    session = session_for(mcp, token)
    names = {tool['name'] for tool in parse(rpc(mcp, token, 'tools/list', {}, session=session))['result']['tools']}
    assert set(example.ALLOWED_TOOLS) <= names
    assert set(example.ALLOWED_TOOLS) == {'whoami', 'read_plan', 'my_queue', 'show_task', 'take_task', 'handoff',
                                          'submit_task'}


def test_dry_run_hides_the_token(capsys, monkeypatch):
    monkeypatch.setenv('ALPHAPLANER_GROK_AGENT_TOKEN', 'secret-agent-token')
    monkeypatch.setenv('ALPHAPLANER_MCP_PUBLIC_URL', 'https://plan.example.com/mcp')
    assert example.main(['--dry-run']) == 0
    out = capsys.readouterr().out
    assert 'secret-agent-token' not in out and json.loads(out)['tools'][0]['authorization'] == '***'


def test_summary_lists_tool_calls_and_text():
    response = {'output': [{'type': 'mcp_call', 'name': 'take_task', 'arguments': '{"task": "OPS-1"}'},
                           {'type': 'message', 'content': [{'type': 'output_text', 'text': 'OPS-1\nEvidence: x'}]}]}
    assert example.summarize(response) == 'tool: take_task {"task": "OPS-1"}\nOPS-1\nEvidence: x'


def test_mcp_accepts_a_bare_token_as_well_as_bearer(mcp, tokens):  # noqa: F811
    token = tokens['ALPHAPLANER_AGENT_TOKEN']
    assert mcp_server.bearer(f'Bearer {token}') == token == mcp_server.bearer(token)
    headers = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}
    assert mcp.post('/mcp', json=INIT, headers=dict(headers, authorization=token)).status_code == 200
    assert mcp.post('/mcp', json=INIT, headers=dict(headers, authorization='Bearer ')).status_code == 401
