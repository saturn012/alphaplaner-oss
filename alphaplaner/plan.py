"""The plan: projects, tasks, agent work, proposals and who may do what.

Pure functions over a JSON-like ``state`` dict: no HTTP and no disk. The web
server, the CLI and the MCP server all go through these rules, so a planner
bot cannot close a task no matter which door it uses.

Task lifecycle::

    todo --take--> doing --submit--> review --accept--> done
                     |  ^               |
                    ask answer        return (back to doing)
                     v  |
                    waiting

Every task keeps a trail of who did what: ``created_by`` / ``accepted_by``
(who proposed the task and which human let it into the plan), ``assignee``
(the agent doing the work), ``submission`` (the result with evidence) and
``done_by`` (the human who accepted the result).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

RISKS = ('L0', 'L1', 'L2')
STATUSES = ('todo', 'doing', 'waiting', 'review', 'done')
VIA = ('ui', 'cli', 'mcp', 'api', 'grok-planner', 'grok-review', 'demo')
TITLE_LIMIT = 200
TEXT_LIMIT = 8000
NOTE_LIMIT = 2000
DEPENDS_LIMIT = 10
PROJECT_ID_RE = re.compile(r'^[a-z][a-z0-9-]{0,31}$')
PROJECT_CODE_RE = re.compile(r'^[A-Z][A-Z0-9]{0,5}$')
TASK_ID_RE = re.compile(r'^[A-Z][A-Z0-9]{0,5}-\d{1,5}$')
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
EVIDENCE_RE = re.compile(r'^[ \t]*evidence[ \t]*[:\-][ \t]*(\S.*)$', re.IGNORECASE | re.MULTILINE)
CONTROL_RE = re.compile(r'[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
EVIDENCE_STUBS = {'none', 'n/a', 'na', 'todo', 'later', 'tbd', '-', '—'}

# What each role may do. The owner is a human; agents do the work; planners
# (for example Grok) read the plan, propose changes and comment — they never
# take, close, accept or delete anything.
PERMISSIONS = {
    'read': ('owner', 'agent', 'planner'),
    'comment': ('owner', 'agent', 'planner'),
    'propose': ('owner', 'agent', 'planner'),
    'take': ('agent',),
    'handoff': ('agent',),
    'ask': ('agent',),
    'submit': ('agent',),
    'release': ('owner', 'agent'),
    'answer': ('owner',),
    'accept': ('owner',),
    'return': ('owner',),
    'create': ('owner',),
    'edit': ('owner',),
    'delete': ('owner',),
    'decide_proposal': ('owner',),
    'grok_run': ('owner',),
}


class PlanError(ValueError):
    """A rejected change; ``code`` is the HTTP status to answer with."""

    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def now_text():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def allowed(actor, action):
    return actor is not None and actor.role in PERMISSIONS.get(action, ())


def require(actor, action):
    if not allowed(actor, action):
        role = actor.role if actor else 'anonymous'
        raise PlanError(f'role "{role}" may not {action.replace("_", " ")}', 403)


# --- state shape -------------------------------------------------------------

def blank_state():
    return {'state_revision': 0, 'projects': [], 'tasks': [], 'counters': {}, 'proposals': [],
            'proposal_counter': 0, 'activity': [], 'audit_log': []}


def normalize(state):
    base = blank_state()
    if not isinstance(state, dict):
        return base
    for key, value in base.items():
        if not isinstance(state.get(key), type(value)):
            state[key] = value
    return state


def log(state, actor_id, action, task='', text=''):
    state['activity'].append({'at': now_text(), 'actor': actor_id, 'action': action,
                              'task': task, 'text': (text or '')[:300]})
    state['activity'] = state['activity'][-1000:]


def _clean_text(value, limit, name, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise PlanError(f'{name} must be text')
    value = CONTROL_RE.sub('', value.replace('\r\n', '\n')).strip()
    if required and not value:
        raise PlanError(f'{name} is required')
    if len(value) > limit:
        raise PlanError(f'{name} is longer than {limit} characters')
    return value


def valid_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _clean_deadline(value):
    if value in (None, ''):
        return None
    if not valid_date(value):
        raise PlanError('deadline must be YYYY-MM-DD')
    return value


# --- projects and tasks ------------------------------------------------------

def find_project(state, project_id):
    return next((item for item in state['projects'] if item['id'] == project_id), None)


def find_task(state, task_id):
    if not isinstance(task_id, str):
        raise PlanError('task id must be text')
    wanted = task_id.strip().upper()
    task = next((item for item in state['tasks'] if item['id'] == wanted), None)
    if task is None:
        raise PlanError(f'task {task_id} not found', 404)
    return task


def create_project(state, actor, data, via='api'):
    require(actor, 'create')
    project_id = _clean_text(data.get('id'), 32, 'project id', True)
    code = _clean_text(data.get('code'), 6, 'project code', True).upper()
    if not PROJECT_ID_RE.fullmatch(project_id) or not PROJECT_CODE_RE.fullmatch(code):
        raise PlanError('project id is lower-case-with-dashes, code is 1-6 capital letters/digits')
    if find_project(state, project_id) or any(item['code'] == code for item in state['projects']):
        raise PlanError('project id or code already exists', 409)
    project = {'id': project_id, 'code': code, 'name': _clean_text(data.get('name'), 80, 'name', True),
               'color': data.get('color') if re.fullmatch(r'#[0-9a-fA-F]{6}', str(data.get('color', ''))) else '#5b6cff',
               'description': _clean_text(data.get('description'), NOTE_LIMIT, 'description'),
               'created_by': actor.id, 'created_at': now_text()}
    state['projects'].append(project)
    log(state, actor.id, 'project.create', '', project['name'])
    return project


def _clean_who(settings, value):
    if value in (None, '', 'owner'):
        return None
    if value == 'any':
        return 'any'
    target = settings.actor(value)
    if target is None:
        raise PlanError(f'unknown actor {value}')
    if target.role == 'planner':
        raise PlanError(f'{value} is a planner and cannot be assigned work')
    return target.id


def _clean_depends(state, value, own_id=None):
    if value in (None, ''):
        return []
    if not isinstance(value, list) or len(value) > DEPENDS_LIMIT:
        raise PlanError(f'depends_on must be a list of up to {DEPENDS_LIMIT} task ids')
    result = []
    for item in value:
        task = find_task(state, item)
        if task['id'] == own_id:
            raise PlanError('a task cannot depend on itself')
        if task['id'] not in result:
            result.append(task['id'])
    return result


def new_task(state, settings, data, created_by, accepted_by, via, proposal=None, model=None):
    """Build and store a task; the caller has already checked permissions."""
    project = find_project(state, data.get('project'))
    if project is None:
        raise PlanError(f"unknown project {data.get('project')!r}")
    risk = data.get('risk') or 'L1'
    if risk not in RISKS:
        raise PlanError('risk must be L0, L1 or L2')
    counter = state['counters'].get(project['id'], 0) + 1
    task = {
        'id': f"{project['code']}-{counter}", 'project': project['id'],
        'title': _clean_text(data.get('title'), TITLE_LIMIT, 'title', True),
        'description': _clean_text(data.get('description'), TEXT_LIMIT, 'description'),
        'deadline': _clean_deadline(data.get('deadline')),
        'who': _clean_who(settings, data.get('who')),
        'depends_on': _clean_depends(state, data.get('depends_on')),
        'risk': risk, 'status': 'todo', 'assignee': None, 'round': 0,
        'created_by': created_by, 'created_at': now_text(), 'via': via if via in VIA else 'api',
        'accepted_by': accepted_by, 'accepted_at': now_text(),
        'proposal': proposal, 'model': model,
        'handoff': None, 'question': None, 'submission': None, 'comments': [],
        'done_by': None, 'done_at': None,
    }
    state['counters'][project['id']] = counter
    state['tasks'].append(task)
    log(state, created_by, 'task.create', task['id'], task['title'])
    return task


def create_task(state, settings, actor, data, via='api'):
    require(actor, 'create')
    return new_task(state, settings, data, actor.id, actor.id, via)


def edit_task(state, settings, actor, task_id, data):
    require(actor, 'edit')
    task = find_task(state, task_id)
    if 'title' in data:
        task['title'] = _clean_text(data['title'], TITLE_LIMIT, 'title', True)
    if 'description' in data:
        task['description'] = _clean_text(data['description'], TEXT_LIMIT, 'description')
    if 'deadline' in data:
        task['deadline'] = _clean_deadline(data['deadline'])
    if 'who' in data:
        task['who'] = _clean_who(settings, data['who'])
    if 'depends_on' in data:
        task['depends_on'] = _clean_depends(state, data['depends_on'], task['id'])
    if 'risk' in data:
        if data['risk'] not in RISKS:
            raise PlanError('risk must be L0, L1 or L2')
        task['risk'] = data['risk']
    log(state, actor.id, 'task.edit', task['id'], ', '.join(sorted(data)))
    return task


def delete_task(state, actor, task_id):
    require(actor, 'delete')
    task = find_task(state, task_id)
    state['tasks'] = [item for item in state['tasks'] if item['id'] != task['id']]
    for item in state['tasks']:
        item['depends_on'] = [dep for dep in item.get('depends_on') or [] if dep != task['id']]
    log(state, actor.id, 'task.delete', task['id'], task['title'])
    return task


def comment(state, actor, task_id, text):
    require(actor, 'comment')
    task = find_task(state, task_id)
    entry = {'id': f"c{len(task['comments']) + 1}", 'at': now_text(), 'actor': actor.id,
             'text': _clean_text(text, TEXT_LIMIT, 'comment', True)}
    task['comments'].append(entry)
    log(state, actor.id, 'task.comment', task['id'], entry['text'])
    return entry


# --- agent work --------------------------------------------------------------

def blocked_by(state, task):
    """Dependencies that are not done yet."""
    done = {item['id'] for item in state['tasks'] if item['status'] == 'done'}
    return [dep for dep in task.get('depends_on') or [] if dep not in done]


def who_allows(task, actor_id):
    return task.get('who') in ('any', actor_id)


def queue(state, actor_id):
    """Tasks this agent may take now, earliest deadline first."""
    items = [task for task in state['tasks']
             if task['status'] == 'todo' and who_allows(task, actor_id) and not blocked_by(state, task)]
    return sorted(items, key=lambda task: (task['deadline'] or '9999-12-31', task['created_at']))


def doing_count(state, actor_id):
    return sum(1 for task in state['tasks'] if task.get('assignee') == actor_id and task['status'] in ('doing', 'waiting'))


def _own(task, actor):
    if task.get('assignee') != actor.id:
        raise PlanError(f"task {task['id']} is not taken by {actor.id}", 409)


def take(state, settings, actor, task_id, plan):
    require(actor, 'take')
    task = find_task(state, task_id)
    plan = _clean_text(plan, NOTE_LIMIT, 'plan', True)
    if task['status'] != 'todo':
        raise PlanError(f"task {task['id']} is {task['status']}, not todo", 409)
    if not who_allows(task, actor.id):
        raise PlanError(f"task {task['id']} is not open to {actor.id}", 409)
    waiting_for = blocked_by(state, task)
    if waiting_for:
        raise PlanError(f"task {task['id']} waits for {', '.join(waiting_for)}", 409)
    if doing_count(state, actor.id) >= settings.wip_limit:
        raise PlanError(f'wip limit reached ({settings.wip_limit}): submit or release a task first', 409)
    if (task.get('handoff') or {}).get('text'):
        task['previous_handoff'] = task['handoff']
    task.update(status='doing', assignee=actor.id, taken_at=now_text(), round=max(task.get('round') or 0, 1),
                handoff={'text': plan, 'at': now_text(), 'actor': actor.id})
    log(state, actor.id, 'task.take', task['id'], plan)
    return task


def handoff(state, actor, task_id, text):
    """A note for the next session: what is done, what is next, where the files are."""
    require(actor, 'handoff')
    task = find_task(state, task_id)
    _own(task, actor)
    task['handoff'] = {'text': _clean_text(text, NOTE_LIMIT, 'handoff', True), 'at': now_text(), 'actor': actor.id}
    log(state, actor.id, 'task.handoff', task['id'], task['handoff']['text'])
    return task


def ask(state, actor, task_id, text):
    require(actor, 'ask')
    task = find_task(state, task_id)
    _own(task, actor)
    if task['status'] != 'doing':
        raise PlanError(f"task {task['id']} is {task['status']}", 409)
    task['status'] = 'waiting'
    task['question'] = {'text': _clean_text(text, NOTE_LIMIT, 'question', True), 'at': now_text(),
                        'actor': actor.id, 'answer': None}
    log(state, actor.id, 'task.ask', task['id'], task['question']['text'])
    return task


def answer(state, actor, task_id, text):
    require(actor, 'answer')
    task = find_task(state, task_id)
    if task['status'] != 'waiting' or not task.get('question'):
        raise PlanError(f"task {task['id']} has no open question", 409)
    task['question'].update(answer=_clean_text(text, NOTE_LIMIT, 'answer', True), answered_by=actor.id,
                            answered_at=now_text())
    task['status'] = 'doing'
    log(state, actor.id, 'task.answer', task['id'], text)
    return task


def evidence_of(text):
    """The text after an ``Evidence:`` line, or '' when it is missing or a stub."""
    match = EVIDENCE_RE.search(text or '')
    if not match:
        return ''
    value = ' '.join(match.group(1).split()).strip(' .;')
    return '' if len(value) < 5 or value.lower() in EVIDENCE_STUBS else value


def submit(state, settings, actor, task_id, text):
    """Hand in the result. An ``Evidence:`` line (a file, a commit, a test command, a link) is required."""
    require(actor, 'submit')
    task = find_task(state, task_id)
    _own(task, actor)
    if task['status'] != 'doing':
        raise PlanError(f"task {task['id']} is {task['status']}, submit only from doing", 409)
    text = _clean_text(text, TEXT_LIMIT, 'result', True)
    evidence = evidence_of(text)
    if not evidence:
        raise PlanError('add a line "Evidence: <file, commit, test command or link>" to the result')
    task['status'] = 'review'
    task['submission'] = {'text': text, 'evidence': evidence, 'at': now_text(), 'actor': actor.id,
                          'round': task.get('round') or 1}
    log(state, actor.id, 'task.submit', task['id'], evidence)
    if task['risk'] in settings.auto_accept_risks:
        _close(task, 'rule:auto-accept-' + task['risk'])
        log(state, 'rule', 'task.accept', task['id'], f"auto-accepted ({task['risk']} with evidence)")
    return task


def _close(task, done_by):
    task.update(status='done', done_by=done_by, done_at=now_text())


def accept(state, actor, task_id, note=''):
    require(actor, 'accept')
    task = find_task(state, task_id)
    if task['status'] == 'done':
        raise PlanError(f"task {task['id']} is already done", 409)
    _close(task, actor.id)
    if note:
        comment(state, actor, task['id'], note)
    log(state, actor.id, 'task.accept', task['id'], note)
    return task


def return_task(state, actor, task_id, text):
    require(actor, 'return')
    task = find_task(state, task_id)
    if task['status'] != 'review':
        raise PlanError(f"task {task['id']} is not in review", 409)
    note = _clean_text(text, NOTE_LIMIT, 'what to fix', True)
    task['status'] = 'doing'
    task['round'] = (task.get('round') or 1) + 1
    comment(state, actor, task['id'], 'Returned: ' + note)
    log(state, actor.id, 'task.return', task['id'], note)
    return task


def release(state, actor, task_id):
    require(actor, 'release')
    task = find_task(state, task_id)
    if task['status'] not in ('doing', 'waiting'):
        raise PlanError(f"task {task['id']} is not in progress", 409)
    if actor.role != 'owner':
        _own(task, actor)
    task.update(status='todo', assignee=None)
    log(state, actor.id, 'task.release', task['id'])
    return task


# --- proposals ---------------------------------------------------------------

ITEM_ACTIONS = ('create', 'reschedule', 'comment')
ITEM_FIELDS = {'action', 'project', 'title', 'description', 'deadline', 'depends_on', 'risk', 'who', 'task',
               'reason', 'text'}


def _clean_item(state, settings, raw, index, local_ids):
    if not isinstance(raw, dict):
        raise PlanError(f'item {index + 1} must be an object')
    action = raw.get('action') or 'create'
    if action not in ITEM_ACTIONS:
        raise PlanError(f'item {index + 1}: action must be one of {", ".join(ITEM_ACTIONS)}')
    item = {'id': f'i{index + 1}', 'action': action, 'status': 'pending', 'edited': False,
            'reason': _clean_text(raw.get('reason'), NOTE_LIMIT, 'reason')}
    if action == 'create':
        project = raw.get('project')
        if not find_project(state, project):
            raise PlanError(f'item {index + 1}: unknown project {project!r}')
        depends = raw.get('depends_on') or []
        if not isinstance(depends, list) or len(depends) > DEPENDS_LIMIT:
            raise PlanError(f'item {index + 1}: depends_on must be a short list')
        for dep in depends:
            if dep not in local_ids:
                find_task(state, dep)
        who = raw.get('who')
        try:
            who = _clean_who(settings, who)
        except PlanError as error:
            # Keep the draft usable, but say why the assignee was dropped so
            # the planner and the owner both see it instead of a silent null.
            who = None
            note = f'assignee dropped: {error}'
            item['reason'] = f"{item['reason']} ({note})" if item['reason'] else note
            item['reason'] = item['reason'][:NOTE_LIMIT]
        item.update(project=project, title=_clean_text(raw.get('title'), TITLE_LIMIT, 'title', True),
                    description=_clean_text(raw.get('description'), TEXT_LIMIT, 'description'),
                    deadline=_clean_deadline(raw.get('deadline')), depends_on=[str(dep) for dep in depends],
                    risk=raw.get('risk') if raw.get('risk') in RISKS else 'L1', who=who)
    else:
        item['task'] = find_task(state, raw.get('task'))['id']
        if action == 'reschedule':
            item['deadline'] = _clean_deadline(raw.get('deadline'))
            if not item['deadline']:
                raise PlanError(f'item {index + 1}: reschedule needs a deadline')
        else:
            item['text'] = _clean_text(raw.get('text'), NOTE_LIMIT, 'text', True)
    return item


def create_proposal(state, settings, actor, data, via='api', model=None, mock=False, requested_by=None):
    """Store a draft change to the plan. Nothing in the plan changes until the owner decides."""
    require(actor, 'propose')
    raw_items = data.get('items') or []
    if not isinstance(raw_items, list) or len(raw_items) > 40 or (not raw_items and data.get('kind') != 'review'):
        raise PlanError('a proposal needs 1-40 items (a weekly review may have none)')
    local_ids = {f'i{index + 1}' for index in range(len(raw_items))}
    items = [_clean_item(state, settings, raw, index, local_ids) for index, raw in enumerate(raw_items)]
    lists = {}
    for name in ('risks', 'questions'):
        value = data.get(name) or []
        if not isinstance(value, list) or len(value) > 20:
            raise PlanError(f'{name} must be a list of up to 20 lines')
        lists[name] = [_clean_text(line, 500, name, True) for line in value]
    state['proposal_counter'] += 1
    proposal = {
        'id': f"P-{state['proposal_counter']}", 'kind': data.get('kind') if data.get('kind') in ('plan', 'review') else 'plan',
        'goal': _clean_text(data.get('goal'), NOTE_LIMIT, 'goal'),
        'summary': _clean_text(data.get('summary'), TEXT_LIMIT, 'summary'),
        'author': actor.id, 'via': via if via in VIA else 'api', 'model': model, 'mock': bool(mock),
        'requested_by': requested_by, 'created_at': now_text(), 'status': 'open',
        'items': items, 'risks': lists['risks'], 'questions': lists['questions'],
        'decided_by': None, 'decided_at': None,
    }
    state['proposals'].append(proposal)
    log(state, actor.id, 'proposal.create', '', f"{proposal['id']}: {proposal['goal'] or proposal['summary']}"[:300])
    return proposal


def find_proposal(state, proposal_id):
    found = next((item for item in state['proposals'] if item['id'] == str(proposal_id).upper()), None)
    if found is None:
        raise PlanError(f'proposal {proposal_id} not found', 404)
    return found


def _dependency_order(items):
    """Accepted items with every in-draft prerequisite (i1, i2, ...) before the items that need it."""
    ids = {item['id'] for item in items}
    ordered, placed, pending = [], set(), list(items)
    while pending:
        ready = [item for item in pending
                 if all(dep in placed or dep not in ids for dep in item.get('depends_on') or [])]
        if not ready:
            raise PlanError('accepted items depend on each other in a cycle: '
                            + ', '.join(item['id'] for item in pending))
        for item in ready:
            ordered.append(item)
            placed.add(item['id'])
            pending.remove(item)
    return ordered


def decide_proposal(state, settings, actor, proposal_id, decisions):
    """Apply the owner's line-by-line decision: accept (maybe edited) or reject each item.

    Accepted ``create`` items become tasks that remember the proposal's author
    (``created_by``) and the human who accepted them (``accepted_by``).
    Items without a decision are rejected, so nothing slips in unseen.
    """
    require(actor, 'decide_proposal')
    proposal = find_proposal(state, proposal_id)
    if proposal['status'] != 'open':
        raise PlanError(f"proposal {proposal['id']} is already {proposal['status']}", 409)
    if not isinstance(decisions, list):
        raise PlanError('decisions must be a list')
    by_item = {}
    for entry in decisions:
        if not isinstance(entry, dict) or entry.get('decision') not in ('accept', 'reject'):
            raise PlanError('each decision is {"item": "i1", "decision": "accept"|"reject", "edits": {...}}')
        by_item[entry.get('item')] = entry
    unknown = set(by_item) - {item['id'] for item in proposal['items']}
    if unknown:
        raise PlanError(f'unknown items: {", ".join(sorted(map(str, unknown)))}')
    chosen = []
    for item in proposal['items']:
        entry = by_item.get(item['id'], {'decision': 'reject'})
        if entry['decision'] == 'reject':
            item['status'] = 'rejected'
            continue
        edits = entry.get('edits') or {}
        if not isinstance(edits, dict) or set(edits) - (ITEM_FIELDS - {'action', 'task'}):
            raise PlanError(f"item {item['id']}: unsupported edits")
        if edits:
            item.update(edits)
            item['edited'] = True
        chosen.append(item)
    created = {}
    for item in _dependency_order(chosen):
        if item['action'] == 'create':
            depends = [created.get(dep, dep) for dep in item.get('depends_on') or []]
            depends = [dep for dep in depends if not re.fullmatch(r'i\d+', str(dep))]
            task = new_task(state, settings, dict(item, depends_on=depends), proposal['author'], actor.id,
                            proposal['via'], proposal['id'], proposal.get('model'))
            created[item['id']] = task['id']
            item['result_task'] = task['id']
        elif item['action'] == 'reschedule':
            task = find_task(state, item['task'])
            task['deadline'] = _clean_deadline(item.get('deadline'))
            log(state, actor.id, 'task.reschedule', task['id'], f"{proposal['id']} by {proposal['author']}")
        else:
            task = find_task(state, item['task'])
            task['comments'].append({'id': f"c{len(task['comments']) + 1}", 'at': now_text(),
                                     'actor': proposal['author'], 'accepted_by': actor.id,
                                     'text': _clean_text(item.get('text'), NOTE_LIMIT, 'text', True)})
        item['status'] = 'accepted'
    accepted = sum(1 for item in proposal['items'] if item['status'] == 'accepted')
    if not proposal['items']:
        proposal['status'] = 'reviewed'
    else:
        proposal['status'] = 'applied' if accepted == len(proposal['items']) else ('partial' if accepted else 'rejected')
    proposal['decided_by'] = actor.id
    proposal['decided_at'] = now_text()
    log(state, actor.id, 'proposal.decide', '', f"{proposal['id']}: {accepted}/{len(proposal['items'])} accepted")
    return proposal


# --- views -------------------------------------------------------------------

def snapshot(state, today=None):
    """A compact plan view for an LLM prompt: open tasks, overdue items, progress per project."""
    today = today or date.today().isoformat()
    projects = []
    for project in state['projects']:
        tasks = [task for task in state['tasks'] if task['project'] == project['id']]
        projects.append({
            'id': project['id'], 'name': project['name'], 'description': project.get('description', ''),
            'done': sum(1 for task in tasks if task['status'] == 'done'), 'total': len(tasks),
            'open_tasks': [{'id': task['id'], 'title': task['title'], 'status': task['status'],
                            'deadline': task['deadline'], 'who': task['who'] or 'owner',
                            'depends_on': task['depends_on'], 'risk': task['risk'],
                            'overdue': bool(task['deadline'] and task['deadline'] < today)}
                           for task in tasks if task['status'] != 'done'],
        })
    recent = [entry for entry in state['activity'][-40:]]
    return {'today': today, 'projects': projects, 'recent_activity': recent}
