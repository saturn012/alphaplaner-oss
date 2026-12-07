import json

import pytest

from alphaplaner import grok


def response_with(draft):
    return {'output': [{'type': 'reasoning', 'summary': []},
                       {'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(draft)}]}]}


def test_request_uses_responses_api_structured_output(settings, state):
    seen = {}

    def transport(_settings, body):
        seen.update(body)
        return response_with({'summary': 's', 'items': [], 'risks': [], 'questions': []})

    settings.xai_model = 'grok-test-model'
    grok.draft(settings, state, 'plan', 'Sell more tea', transport=transport)
    assert seen['model'] == 'grok-test-model'
    fmt = seen['text']['format']
    assert fmt['type'] == 'json_schema' and fmt['strict'] is True
    assert set(fmt['schema']['required']) == {'summary', 'items', 'risks', 'questions'}
    context = json.loads(seen['input'][1]['content'])
    assert context['goal'] == 'Sell more tea'
    assert {project['id'] for project in context['plan']['projects']} == {'website', 'launch', 'ops'}
    assert all(agent['role'] == 'agent' for agent in context['agents'])


def test_nulls_are_dropped(settings, state):
    draft = {'summary': 's', 'risks': ['r'], 'questions': ['q'], 'items': [
        {'action': 'comment', 'task': 'LCH-1', 'text': 'hi', 'project': None, 'title': None}]}
    result = grok.draft(settings, state, 'review', transport=lambda *_: response_with(draft))
    assert result['items'] == [{'action': 'comment', 'task': 'LCH-1', 'text': 'hi'}]


@pytest.mark.parametrize('payload,message', [
    ({'output': []}, 'no output_text'),
    ({'output': [{'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'no'}]}]}, 'refused'),
    ({'output_text': 'not json'}, 'invalid JSON'),
    ({'output_text': '[]'}, 'unexpected shape'),
])
def test_bad_responses_raise(settings, state, payload, message):
    with pytest.raises(grok.GrokError, match=message):
        grok.draft(settings, state, 'review', transport=lambda *_: payload)


def test_http_transport_needs_key(settings):
    settings.xai_api_key = ''
    with pytest.raises(grok.GrokError, match='XAI_API_KEY'):
        grok.http_transport(settings, {})


def test_http_transport_sends_bearer_key(settings, monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"output_text": "{}"}'

    def fake_urlopen(request, timeout):
        captured['url'] = request.full_url
        captured['auth'] = request.get_header('Authorization')
        return Response()

    monkeypatch.setattr(grok.urllib.request, 'urlopen', fake_urlopen)
    settings.xai_api_key = 'xai-test-key'
    grok.http_transport(settings, {'model': 'm'})
    assert captured == {'url': 'https://api.x.ai/v1/responses', 'auth': 'Bearer xai-test-key'}


def test_goal_required(settings, state):
    with pytest.raises(ValueError, match='goal'):
        grok.draft(settings, state, 'plan', '  ', transport=lambda *_: {})
