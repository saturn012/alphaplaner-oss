from alphaplaner import cli

PROPOSAL = {'id': 'P-9', 'kind': 'plan', 'author': 'grok', 'via': 'grok-planner', 'model': 'm', 'mock': True,
            'status': 'open', 'summary': 's', 'risks': ['r'], 'questions': ['q'], 'items': [
                {'id': 'i1', 'action': 'create', 'project': 'ops', 'title': 'A', 'deadline': None},
                {'id': 'i2', 'action': 'reschedule', 'task': 'OPS-2', 'deadline': '2030-01-01'},
                {'id': 'i3', 'action': 'comment', 'task': 'OPS-1', 'text': 'hello'}]}


def test_review_interactively_accept_edit_reject():
    answers = iter(['a', 'e', '2030-02-02', 'r'])
    out = []
    decisions = cli.review_interactively(PROPOSAL, ask=lambda _prompt: next(answers), out=out.append)
    assert decisions == [{'item': 'i1', 'decision': 'accept', 'edits': {}},
                         {'item': 'i2', 'decision': 'accept', 'edits': {'deadline': '2030-02-02'}},
                         {'item': 'i3', 'decision': 'reject'}]
    assert out == ['Accepting 2 of 3 items.']


def test_empty_answer_rejects():
    decisions = cli.review_interactively(PROPOSAL, ask=lambda _prompt: '', out=lambda _line: None)
    assert all(item['decision'] == 'reject' for item in decisions)


def test_show_proposal_marks_mock_and_author():
    out = []
    cli.show_proposal(PROPOSAL, out=out.append)
    assert out[0].startswith('P-9 [plan] by grok via grok-planner model m (mock)')
    assert any('risk: r' in line for line in out) and any('question: q' in line for line in out)


def test_show_proposal_prints_new_task_descriptions():
    out = []
    proposal = {'id': 'P-9', 'kind': 'plan', 'author': 'grok', 'via': 'grok-planner', 'status': 'open', 'items': [
        {'id': 'i1', 'action': 'create', 'project': 'ops', 'title': 'Pay supplier', 'description': 'Invoice 42, due Friday'}]}
    cli.show_proposal(proposal, out=out.append)
    assert any('Invoice 42, due Friday' in line for line in out)


def test_decide_marks_a_review_without_changes_as_reviewed(monkeypatch, capsys):
    calls = []

    def fake_api(method, path, body=None):
        calls.append((method, path, body))
        return {'result': {'id': 'P-8', 'status': 'reviewed', 'items': []}}
    monkeypatch.setattr(cli, 'api', fake_api)
    cli._decide({'id': 'P-8', 'items': []}, ask=lambda prompt: 'n')
    assert calls == [] and 'P-8 stays open' in capsys.readouterr().out
    cli._decide({'id': 'P-8', 'items': []}, ask=lambda prompt: 'y')
    assert calls == [('POST', '/api/proposals/P-8/decide', {'decisions': []})]
    assert 'P-8: reviewed' in capsys.readouterr().out
