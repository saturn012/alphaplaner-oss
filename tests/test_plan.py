from datetime import date, timedelta

import pytest

from alphaplaner import plan
from alphaplaner.plan import PlanError


def test_demo_is_consistent(state):
    ids = [task['id'] for task in state['tasks']]
    assert len(ids) == len(set(ids))
    for task in state['tasks']:
        assert set(task['depends_on']) <= set(ids)
        assert task['created_by'] and task['accepted_by']


def test_agent_flow_take_handoff_ask_answer_submit_accept(state, settings, actors):
    coder, owner = actors['coder'], actors['owner']
    task = plan.queue(state, 'coder')[0]
    plan.take(state, settings, coder, task['id'], 'Plan: do it')
    plan.handoff(state, coder, task['id'], 'Half done, next: tests')
    plan.ask(state, coder, task['id'], 'Which provider?')
    assert task['status'] == 'waiting'
    plan.answer(state, owner, task['id'], 'The cheaper one')
    with pytest.raises(PlanError, match='Evidence'):
        plan.submit(state, settings, coder, task['id'], 'Done, trust me')
    plan.submit(state, settings, coder, task['id'], 'Done.\nEvidence: report.md and `pytest -q` green')
    assert task['status'] == 'review' and task['submission']['evidence'].startswith('report.md')
    plan.accept(state, owner, task['id'])
    assert task['status'] == 'done' and task['done_by'] == 'owner'


@pytest.mark.parametrize('text', ['Evidence: none', 'Evidence: TODO', 'Evidence: -', 'no evidence line'])
def test_stub_evidence_is_rejected(text):
    assert plan.evidence_of(text) == ''


def test_return_bumps_round(state, settings, actors):
    task = plan.find_task(state, 'WEB-4')
    plan.return_task(state, actors['owner'], 'WEB-4', 'Also check the header')
    assert task['status'] == 'doing' and task['round'] == 2


def test_dependencies_block_take(state, settings, actors):
    with pytest.raises(PlanError, match='waits for'):
        plan.take(state, settings, actors['coder'], 'WEB-3', 'go')


def test_take_respects_who_and_wip(state, settings, actors):
    with pytest.raises(PlanError, match='not open'):
        plan.take(state, settings, actors['coder'], 'LCH-1', 'go')
    settings.wip_limit = 1
    with pytest.raises(PlanError, match='wip limit'):
        plan.take(state, settings, actors['coder'], 'OPS-1', 'go')


def test_auto_accept_only_for_configured_risk(state, settings, actors):
    settings.auto_accept_risks = ('L0',)
    coder = actors['coder']
    plan.take(state, settings, coder, 'OPS-1', 'compare')
    task = plan.submit(state, settings, coder, 'OPS-1', 'Table.\nEvidence: docs/shipping.md')
    assert task['status'] == 'done' and task['done_by'] == 'rule:auto-accept-L0'


@pytest.mark.parametrize('action', ['take', 'submit', 'accept', 'return', 'delete', 'create', 'edit',
                                    'decide_proposal', 'answer', 'release', 'grok_run'])
def test_planner_role_is_limited(actors, action):
    assert not plan.allowed(actors['grok'], action)


def test_planner_may_read_comment_propose(actors):
    for action in ('read', 'comment', 'propose'):
        assert plan.allowed(actors['grok'], action)


def test_proposal_line_by_line_with_provenance(state, settings, actors):
    grok, owner = actors['grok'], actors['owner']
    later = (date.today() + timedelta(days=10)).isoformat()
    proposal = plan.create_proposal(state, settings, grok, {'goal': 'Grow newsletter', 'items': [
        {'action': 'create', 'project': 'launch', 'title': 'Pick a newsletter tool', 'deadline': later},
        {'action': 'create', 'project': 'launch', 'title': 'Import subscribers', 'depends_on': ['i1']},
        {'action': 'create', 'project': 'launch', 'title': 'Buy ads'},
        {'action': 'reschedule', 'task': 'OPS-2', 'deadline': later},
        {'action': 'comment', 'task': 'LCH-1', 'text': 'Price check done?'}],
        'risks': ['List is small'], 'questions': ['Budget?']}, via='mcp')
    before = len(state['tasks'])
    assert len(state['tasks']) == before  # nothing written yet
    plan.decide_proposal(state, settings, owner, proposal['id'], [
        {'item': 'i1', 'decision': 'accept', 'edits': {'title': 'Pick a newsletter tool (free tier)'}},
        {'item': 'i2', 'decision': 'accept'},
        {'item': 'i4', 'decision': 'accept'},
        {'item': 'i5', 'decision': 'accept'}])
    assert proposal['status'] == 'partial'
    assert [item['status'] for item in proposal['items']] == ['accepted', 'accepted', 'rejected', 'accepted', 'accepted']
    first = plan.find_task(state, proposal['items'][0]['result_task'])
    second = plan.find_task(state, proposal['items'][1]['result_task'])
    assert first['title'].endswith('(free tier)') and proposal['items'][0]['edited']
    assert second['depends_on'] == [first['id']]
    for task in (first, second):
        assert (task['created_by'], task['accepted_by'], task['proposal'], task['via']) == ('grok', 'owner', proposal['id'], 'mcp')
        assert task['accepted_at']
    assert plan.find_task(state, 'OPS-2')['deadline'] == later
    note = plan.find_task(state, 'LCH-1')['comments'][-1]
    assert (note['actor'], note['accepted_by']) == ('grok', 'owner')
    assert len(state['tasks']) == before + 2
    with pytest.raises(PlanError, match='already'):
        plan.decide_proposal(state, settings, owner, proposal['id'], [])


def test_planner_cannot_decide_own_proposal(state, settings, actors):
    proposal = plan.create_proposal(state, settings, actors['grok'], {'items': [
        {'action': 'create', 'project': 'ops', 'title': 'x'}]})
    with pytest.raises(PlanError) as error:
        plan.decide_proposal(state, settings, actors['grok'], proposal['id'], [{'item': 'i1', 'decision': 'accept'}])
    assert error.value.code == 403


def test_unknown_assignee_in_proposal_is_reported(state, settings, actors):
    proposal = plan.create_proposal(state, settings, actors['grok'], {'items': [
        {'action': 'create', 'project': 'ops', 'title': 'Typo in who', 'who': 'grok_agent', 'reason': 'agent task'},
        {'action': 'create', 'project': 'ops', 'title': 'Planner as who', 'who': 'grok'},
        {'action': 'create', 'project': 'ops', 'title': 'Valid who', 'who': 'coder'},
    ]})
    typo, planner, valid = proposal['items']
    assert typo['who'] is None and typo['reason'] == 'agent task (assignee dropped: unknown actor grok_agent)'
    assert planner['who'] is None and 'assignee dropped' in planner['reason'] and 'planner' in planner['reason']
    assert valid['who'] == 'coder' and valid['reason'] == ''


def test_bad_proposals_are_rejected(state, settings, actors):
    grok = actors['grok']
    for items in ([], [{'action': 'create', 'project': 'nope', 'title': 'x'}],
                  [{'action': 'reschedule', 'task': 'WEB-404', 'deadline': '2030-01-01'}],
                  [{'action': 'create', 'project': 'ops', 'title': 'x', 'deadline': '31.12.2030'}],
                  [{'action': 'delete', 'task': 'WEB-2'}]):
        with pytest.raises(PlanError):
            plan.create_proposal(state, settings, grok, {'items': items})


def test_delete_cleans_dependencies(state, actors):
    plan.delete_task(state, actors['owner'], 'LCH-1')
    assert all('LCH-1' not in task['depends_on'] for task in state['tasks'])


def test_control_characters_are_stripped_from_text():
    assert plan._clean_text('ok\x1b[2J\x07 done\r\nnext\u202e', 100, 'text') == 'ok[2J done\nnext'


def test_demo_works_with_custom_actor_ids_and_wip_limit_one(tmp_path):
    from alphaplaner.config import Actor, load_settings
    from alphaplaner.demo import build_demo
    actors = [Actor('alice', 'Alice', 'human', 'owner', 'A_TOKEN'), Actor('bot', 'Bot', 'agent', 'agent', 'B_TOKEN'),
              Actor('helper', 'Helper', 'agent', 'planner', 'H_TOKEN')]
    settings = load_settings(state_path=tmp_path / 's.json', actors=actors, wip_limit=1)
    state = build_demo(settings)
    assert {task['created_by'] for task in state['tasks']} == {'alice', 'helper'}
    assert settings.wip_limit == 1


def test_blank_evidence_line_does_not_borrow_the_next_line():
    assert plan.evidence_of('Done.\nEvidence:\nwill add the commit later') == ''
    assert plan.evidence_of('Done.\n  evidence - commit 1a2b3c4') == 'commit 1a2b3c4'


def test_weekly_review_without_changes_is_saved(state, settings, actors):
    proposal = plan.create_proposal(state, settings, actors['grok'], {'kind': 'review', 'summary': 'All on track.', 'items': []})
    assert proposal['items'] == [] and proposal['status'] == 'open'
    assert plan.decide_proposal(state, settings, actors['owner'], proposal['id'], [])['status'] == 'reviewed'
    with pytest.raises(plan.PlanError):
        plan.create_proposal(state, settings, actors['grok'], {'kind': 'plan', 'items': []})


def test_prerequisite_listed_later_in_the_draft_is_kept(state, settings, actors):
    proposal = plan.create_proposal(state, settings, actors['grok'], {'items': [
        {'project': 'ops', 'title': 'Ship the order', 'depends_on': ['i2']},
        {'project': 'ops', 'title': 'Pack the order'}]})
    plan.decide_proposal(state, settings, actors['owner'], proposal['id'],
                         [{'item': 'i1', 'decision': 'accept'}, {'item': 'i2', 'decision': 'accept'}])
    ship = plan.find_task(state, proposal['items'][0]['result_task'])
    assert ship['depends_on'] == [proposal['items'][1]['result_task']]


def test_dependency_cycle_in_a_draft_is_refused(state, settings, actors):
    proposal = plan.create_proposal(state, settings, actors['grok'], {'items': [
        {'project': 'ops', 'title': 'A', 'depends_on': ['i2']}, {'project': 'ops', 'title': 'B', 'depends_on': ['i1']}]})
    with pytest.raises(plan.PlanError, match='cycle'):
        plan.decide_proposal(state, settings, actors['owner'], proposal['id'],
                             [{'item': 'i1', 'decision': 'accept'}, {'item': 'i2', 'decision': 'accept'}])


def test_taking_a_released_task_keeps_the_previous_handoff(state, settings, actors):
    plan.handoff(state, actors['coder'], 'WEB-2', 'Stopped at variants.')
    plan.release(state, actors['coder'], 'WEB-2')
    task = plan.take(state, settings, actors['coder'], 'WEB-2', 'Continue with variants.')
    assert task['previous_handoff']['text'] == 'Stopped at variants.'
    assert task['handoff']['text'] == 'Continue with variants.'
