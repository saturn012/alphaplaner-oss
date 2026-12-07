"""Grok Planner: ask Grok (xAI API) for a draft plan or a weekly review.

Grok only *drafts*. The draft is stored as a proposal; the owner accepts,
edits or rejects every line before anything is written to the plan.

API: xAI Responses API (``POST {XAI_BASE_URL}/responses``) with structured
outputs (``text.format`` = JSON schema), see
https://docs.grok.com/developers/model-capabilities/text/structured-outputs. The key comes from
``XAI_API_KEY``; the model from ``XAI_MODEL`` (default ``grok-4.7``).

``XAI_MOCK=1`` swaps the network call for a deterministic local draft, so the
flow can be tried and tested without a key. This integration has been tested
against a mock only.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, timedelta

from .plan import PlanError, snapshot

TIMEOUT = 120

_STR_OR_NULL = {'type': ['string', 'null']}
ITEM_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['action', 'project', 'title', 'description', 'deadline', 'depends_on', 'risk', 'who', 'task',
                 'reason', 'text'],
    'properties': {
        'action': {'type': 'string', 'enum': ['create', 'reschedule', 'comment']},
        'project': _STR_OR_NULL, 'title': _STR_OR_NULL, 'description': _STR_OR_NULL,
        'deadline': {'type': ['string', 'null'], 'description': 'YYYY-MM-DD'},
        'depends_on': {'type': 'array', 'items': {'type': 'string'},
                       'description': 'existing task ids like WEB-3, or i1/i2 for items of this draft'},
        'risk': {'type': 'string', 'enum': ['L0', 'L1', 'L2']},
        'who': {'type': ['string', 'null'], 'description': 'agent id, "any", or null for the owner'},
        'task': {'type': ['string', 'null'], 'description': 'existing task id for reschedule/comment'},
        'reason': {'type': 'string'},
        'text': {'type': ['string', 'null'], 'description': 'comment text for action=comment'},
    },
}
DRAFT_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['summary', 'items', 'risks', 'questions'],
    'properties': {
        'summary': {'type': 'string'},
        'items': {'type': 'array', 'items': ITEM_SCHEMA},
        'risks': {'type': 'array', 'items': {'type': 'string'}},
        'questions': {'type': 'array', 'items': {'type': 'string'}},
    },
}

PLAN_PROMPT = """You are the planning partner in a shared task plan used by a human owner and AI coding agents.
You plan and think about the business side; other agents write the code.
Given the goal and the current plan, draft the work: concrete tasks (one outcome each, small enough for one
agent session), realistic deadlines (YYYY-MM-DD, after today), dependencies, risks and the questions the owner
must answer. Prefer reusing existing projects. Use action "create" for new tasks, "reschedule" to move an
existing deadline, "comment" to leave a note on an existing task. Set "who" to an agent id or "any" only for
work an agent can do alone; keep decisions, money and outreach with the owner (who = null).
Use null for fields that do not apply. Your draft is reviewed line by line by the owner before anything changes."""

REVIEW_PROMPT = """You are the planning partner in a shared task plan used by a human owner and AI coding agents.
Write the weekly review of the plan: what moved, what is overdue or stuck, what is blocked by dependencies or
by unanswered questions. In "summary" give a short review (5-10 lines). In "items" suggest only changes that
help: reschedule overdue tasks, comment on stuck ones, create missing follow-ups. Use null for fields that do
not apply. Every item is reviewed by the owner before anything changes."""


class GrokError(RuntimeError):
    pass


def _extract_text(payload):
    """Return the JSON text from a Responses API payload."""
    if isinstance(payload.get('output_text'), str):
        return payload['output_text']
    for item in payload.get('output') or []:
        if item.get('type') != 'message':
            continue
        for part in item.get('content') or []:
            if part.get('type') == 'output_text' and isinstance(part.get('text'), str):
                return part['text']
            if part.get('type') == 'refusal':
                raise GrokError('Grok refused: ' + str(part.get('refusal', ''))[:300])
    raise GrokError('no output_text in the xAI response')


def http_transport(settings, body):
    if not settings.xai_api_key:
        raise GrokError('XAI_API_KEY is not set (or set XAI_MOCK=1 to try the flow with a local mock)')
    request = urllib.request.Request(
        settings.xai_base_url + '/responses', data=json.dumps(body).encode('utf-8'), method='POST',
        headers={'Authorization': f'Bearer {settings.xai_api_key}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        detail = error.read().decode('utf-8', 'replace')[:300]
        raise GrokError(f'xAI API answered {error.code}: {detail}') from error
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise GrokError(f'xAI API request failed: {error}') from error


def mock_transport(settings, body):
    """Deterministic stand-in for the xAI API: builds a small draft from the prompt it was given."""
    context = json.loads(body['input'][1]['content'])
    projects = context['plan']['projects']
    today = date.fromisoformat(context['plan']['today'])
    goal = context.get('goal') or 'Weekly review'
    project = projects[0]['id'] if projects else None
    overdue = [task for item in projects for task in item['open_tasks'] if task['overdue']]
    if context['mode'] == 'review':
        draft = {'summary': f"Mock review: {sum(len(p['open_tasks']) for p in projects)} open tasks, "
                            f"{len(overdue)} overdue.",
                 'items': [{'action': 'reschedule', 'task': task['id'], 'deadline': (today + timedelta(days=7)).isoformat(),
                            'reason': 'Overdue; move one week out or drop it.'} for task in overdue[:3]],
                 'risks': ['Overdue work hides real priorities.'] if overdue else [],
                 'questions': ['Which overdue task can be dropped?'] if overdue else []}
        if not draft['items'] and projects and projects[0]['open_tasks']:
            draft['items'] = [{'action': 'comment', 'task': projects[0]['open_tasks'][0]['id'],
                               'text': 'Still the most important open task?', 'reason': 'Check focus.'}]
    else:
        draft = {'summary': f'Mock draft for: {goal}',
                 'items': [{'action': 'create', 'project': project, 'title': f'Define success for: {goal}'[:200],
                            'deadline': (today + timedelta(days=2)).isoformat(), 'risk': 'L0', 'who': None,
                            'depends_on': [], 'reason': 'Agree on the outcome first.'},
                           {'action': 'create', 'project': project, 'title': 'Draft the first version',
                            'deadline': (today + timedelta(days=7)).isoformat(), 'risk': 'L1', 'who': 'any',
                            'depends_on': ['i1'], 'reason': 'Agent work once the outcome is clear.'}],
                 'risks': ['Scope may grow before the first version ships.'],
                 'questions': ['What is the deadline that matters to you?']}
    for item in draft['items']:
        for key in ITEM_SCHEMA['required']:
            item.setdefault(key, [] if key == 'depends_on' else ('L1' if key == 'risk' else ('' if key == 'reason' else None)))
    return {'id': 'mock', 'model': body['model'], 'output': [
        {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': json.dumps(draft)}]}]}


def build_request(settings, state, mode, goal='', today=None):
    agents = [actor.public() for actor in settings.actors if actor.role == 'agent']
    context = {'mode': mode, 'goal': goal, 'agents': agents, 'plan': snapshot(state, today)}
    return {
        'model': settings.xai_model,
        'input': [{'role': 'system', 'content': PLAN_PROMPT if mode == 'plan' else REVIEW_PROMPT},
                  {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
        'text': {'format': {'type': 'json_schema', 'name': 'plan_draft', 'schema': DRAFT_SCHEMA, 'strict': True}},
        'store': False,
    }


def _without_nulls(item):
    return {key: value for key, value in item.items() if value is not None}


def draft(settings, state, mode='plan', goal='', transport=None, today=None):
    """Ask Grok and return ``{'summary','items','risks','questions'}`` (not yet validated against the plan)."""
    if mode not in ('plan', 'review'):
        raise PlanError('mode must be plan or review')
    if mode == 'plan' and not (goal or '').strip():
        raise PlanError('goal is required')
    if transport is None:
        transport = mock_transport if settings.xai_mock else http_transport
    payload = transport(settings, build_request(settings, state, mode, goal.strip(), today))
    try:
        result = json.loads(_extract_text(payload))
    except ValueError as error:
        raise GrokError('Grok returned invalid JSON') from error
    if not isinstance(result, dict) or not isinstance(result.get('items'), list):
        raise GrokError('Grok returned an unexpected shape')
    result['items'] = [_without_nulls(item) for item in result['items'] if isinstance(item, dict)]
    return result
