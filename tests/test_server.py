import json

import pytest

from alphaplaner.server import create_app
from helpers import auth, saved


def test_api_requires_token(client):
    assert client.get('/api/health').status_code == 200
    assert client.get('/api/state').status_code == 401
    assert client.get('/api/state', headers={'Authorization': 'Bearer wrong'}).status_code == 401
    assert client.post('/api/tasks/WEB-4/accept', json={}).status_code == 401
    assert client.get('/api/state', headers=auth('owner')).status_code == 200


def test_static_ui_is_served_with_strict_csp(client):
    response = client.get('/')
    assert response.status_code == 200 and b'Plan with Grok' in response.data
    policy = response.headers['Content-Security-Policy']
    assert "script-src 'self'" in policy and 'unsafe-inline' not in policy
    assert client.get('/../alphaplaner/config.py').status_code == 404


def test_state_hides_audit_log_and_tokens(client, tokens):
    body = client.get('/api/state', headers=auth('owner')).get_data(as_text=True)
    assert 'audit_log' not in json.loads(body)
    for value in tokens.values():
        assert value not in body


@pytest.mark.parametrize('method,path', [
    ('post', '/api/tasks/WEB-4/accept'), ('delete', '/api/tasks/WEB-4'), ('post', '/api/tasks/OPS-1/take'),
    ('post', '/api/tasks/WEB-4/return'), ('patch', '/api/tasks/WEB-4'), ('post', '/api/tasks'),
    ('post', '/api/proposals/P-2/decide'), ('post', '/api/grok/plan'), ('post', '/api/tasks/WEB-2/release')])
def test_planner_cannot_close_delete_take_or_decide(client, settings, method, path):
    before = saved(settings)
    response = getattr(client, method)(path, headers=auth('grok'), json={'text': 'x', 'plan': 'x', 'title': 'x',
                                                                         'project': 'ops', 'decisions': []})
    assert response.status_code == 403, response.get_json()
    after = saved(settings)
    assert after['tasks'] == before['tasks'] and after['state_revision'] == before['state_revision']


def test_planner_reads_comments_and_proposes(client, settings):
    assert client.get('/api/state', headers=auth('grok')).status_code == 200
    response = client.post('/api/tasks/LCH-1/comment', headers=auth('grok'), json={'text': 'Check margins'})
    assert response.status_code == 200
    response = client.post('/api/proposals', headers=auth('grok'), json={
        'via': 'mcp', 'goal': 'g', 'items': [{'action': 'create', 'project': 'ops', 'title': 'Renew domain'}]})
    proposal = response.get_json()['result']
    assert proposal['author'] == 'grok' and proposal['status'] == 'open'
    assert not any(task['title'] == 'Renew domain' for task in saved(settings)['tasks'])
    response = client.post(f"/api/proposals/{proposal['id']}/decide", headers=auth('owner'),
                           json={'decisions': [{'item': 'i1', 'decision': 'accept'}]})
    task_id = response.get_json()['result']['items'][0]['result_task']
    task = client.get(f'/api/tasks/{task_id}', headers=auth('owner')).get_json()
    assert (task['created_by'], task['accepted_by'], task['via']) == ('grok', 'owner', 'mcp')


def test_agent_cannot_accept_own_work(client):
    response = client.post('/api/tasks/WEB-4/accept', headers=auth('coder'), json={})
    assert response.status_code == 403
    assert client.post('/api/tasks/WEB-4/accept', headers=auth('owner'), json={}).status_code == 200


def test_stale_revision_is_409(client):
    revision = client.get('/api/state', headers=auth('owner')).get_json()['state_revision']
    headers = dict(auth('owner'), **{'If-Match': str(revision)})
    assert client.post('/api/tasks/LCH-1/comment', headers=headers, json={'text': 'one'}).status_code == 200
    assert client.post('/api/tasks/LCH-1/comment', headers=headers, json={'text': 'two'}).status_code == 409


def test_grok_without_key_fails_cleanly_and_plan_still_works(client):
    response = client.post('/api/grok/plan', headers=auth('owner'), json={'goal': 'Sell more tea'})
    assert response.status_code == 502 and 'XAI_API_KEY' in response.get_json()['error']
    assert client.get('/api/state', headers=auth('owner')).get_json()['grok']['ready'] is False
    assert client.post('/api/tasks/LCH-1/comment', headers=auth('owner'), json={'text': 'ok'}).status_code == 200


def test_plan_with_grok_mock_end_to_end(make_client, settings):
    client = make_client(xai_mock=True)
    before = len(saved(settings)['tasks'])
    response = client.post('/api/grok/plan', headers=auth('owner'), json={'goal': 'Open a pop-up shop'})
    assert response.status_code == 200, response.get_json()
    proposal = response.get_json()['result']
    assert (proposal['author'], proposal['via'], proposal['requested_by'], proposal['mock']) == ('grok', 'grok-planner', 'owner', True)
    assert proposal['model'] == settings.xai_model
    assert len(saved(settings)['tasks']) == before
    decisions = [{'item': 'i1', 'decision': 'accept', 'edits': {'title': 'Agree on pop-up goals'}},
                 {'item': 'i2', 'decision': 'accept'}]
    result = client.post(f"/api/proposals/{proposal['id']}/decide", headers=auth('owner'),
                         json={'decisions': decisions}).get_json()['result']
    tasks = {task['id']: task for task in saved(settings)['tasks']}
    first, second = (tasks[item['result_task']] for item in result['items'])
    assert first['title'] == 'Agree on pop-up goals' and second['depends_on'] == [first['id']]
    assert first['created_by'] == 'grok' and first['accepted_by'] == 'owner' and first['model'] == settings.xai_model


def test_weekly_review_mock(make_client):
    client = make_client(xai_mock=True)
    proposal = client.post('/api/grok/review', headers=auth('owner'), json={}).get_json()['result']
    assert proposal['kind'] == 'review' and 'overdue' in proposal['summary']
    assert all(item['action'] in ('reschedule', 'comment', 'create') for item in proposal['items'])


def test_grok_draft_with_unknown_project_is_rejected(make_client):
    def transport(settings, body):
        draft = {'summary': 's', 'risks': [], 'questions': [], 'items': [
            {'action': 'create', 'project': 'mars', 'title': 'x', 'description': None, 'deadline': None,
             'depends_on': [], 'risk': 'L1', 'who': None, 'task': None, 'reason': '', 'text': None}]}
        return {'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(draft)}]}]}
    client = make_client(transport=transport)
    response = client.post('/api/grok/plan', headers=auth('owner'), json={'goal': 'x'})
    assert response.status_code == 400 and 'unknown project' in response.get_json()['error']


def test_insecure_mode_acts_as_owner(make_client):
    client = make_client(insecure_no_auth=True)
    assert client.get('/api/me').get_json()['actor']['role'] == 'owner'


def test_main_refuses_to_start_without_tokens(monkeypatch, tokens):
    from alphaplaner import server
    for key in tokens:
        monkeypatch.delenv(key)
    with pytest.raises(SystemExit, match='No API token'):
        server.main()


def test_default_host_is_localhost(settings):
    assert settings.host == '127.0.0.1'
    assert create_app(settings) is not None


def test_insecure_mode_ignores_foreign_host_header(make_client):
    client = make_client(insecure_no_auth=True)
    assert client.get('/api/me', headers={'Host': 'evil.example:8741'}).status_code == 401
    assert client.get('/api/me', headers={'Host': '127.0.0.1:8741'}).status_code == 200


def test_shared_token_authenticates_nobody(monkeypatch, settings, tokens):
    from alphaplaner import server
    monkeypatch.setenv('ALPHAPLANER_GROK_TOKEN', tokens['ALPHAPLANER_OWNER_TOKEN'])
    assert settings.actor_for_token(tokens['ALPHAPLANER_OWNER_TOKEN']) is None
    with pytest.raises(SystemExit, match='same API token'):
        server.main()


def test_state_marks_actors_without_a_token_inactive(client, monkeypatch):
    monkeypatch.delenv('ALPHAPLANER_GROK_AGENT_TOKEN', raising=False)
    actors = {item['id']: item for item in client.get('/api/state', headers=auth('owner')).json['actors']}
    assert actors['coder']['active'] is True and actors['grok-agent']['active'] is False
