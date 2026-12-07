"""``alphaplan``: the command line for people and agents.

Talks to the running server over HTTP (``ALPHAPLANER_URL``, default
http://127.0.0.1:8741) with the token in ``ALPHAPLANER_TOKEN``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

from .config import load_dotenv


class ApiError(RuntimeError):
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


def api(method, path, data=None, token=None):
    base = os.environ.get('ALPHAPLANER_URL', 'http://127.0.0.1:8741').rstrip('/')
    token = token if token is not None else os.environ.get('ALPHAPLANER_TOKEN', '')
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    body = None if data is None else json.dumps(data).encode('utf-8')
    request = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        try:
            message = json.loads(error.read().decode('utf-8')).get('error', '')
        except ValueError:
            message = ''
        raise ApiError(f'{error.code}: {message or error.reason}', error.code) from error
    except urllib.error.URLError as error:
        raise ApiError(f'cannot reach {base}: {error.reason}') from error


def _line(task):
    extra = []
    if task.get('deadline'):
        extra.append('due ' + task['deadline'])
    if task.get('who'):
        extra.append('for ' + task['who'])
    if task.get('assignee'):
        extra.append('taken by ' + task['assignee'])
    if task.get('created_by') and task.get('created_by') != task.get('accepted_by'):
        extra.append(f"proposed by {task['created_by']}, accepted by {task['accepted_by']}")
    return f"{task['id']:<8} {task['status']:<8} {task['title']}" + (f"  ({'; '.join(extra)})" if extra else '')


def show_proposal(proposal, out=print):
    out(f"{proposal['id']} [{proposal['kind']}] by {proposal['author']} via {proposal['via']}"
        + (f" model {proposal['model']}" if proposal.get('model') else '')
        + (' (mock)' if proposal.get('mock') else '') + f" — {proposal['status']}")
    if proposal.get('summary'):
        out('  ' + proposal['summary'].replace('\n', '\n  '))
    for item in proposal['items']:
        if item['action'] == 'create':
            what = f"create in {item['project']}: {item['title']}"
            if item.get('deadline'):
                what += f" (due {item['deadline']})"
            if item.get('depends_on'):
                what += f" after {', '.join(item['depends_on'])}"
            if item.get('description'):
                what += '\n      ' + item['description'].replace('\n', '\n      ')
        elif item['action'] == 'reschedule':
            what = f"reschedule {item['task']} to {item['deadline']}"
        else:
            what = f"comment on {item['task']}: {item.get('text', '')}"
        out(f"  {item['id']}: {what}" + (f" — {item['reason']}" if item.get('reason') else ''))
    for risk in proposal.get('risks') or []:
        out('  risk: ' + risk)
    for question in proposal.get('questions') or []:
        out('  question: ' + question)


def review_interactively(proposal, ask=input, out=print):
    """Walk through the draft line by line: accept, edit or reject each item."""
    decisions = []
    for item in proposal['items']:
        label = item.get('title') or item.get('task')
        while True:
            choice = (ask(f"{item['id']} {item['action']} {label} — [a]ccept / [e]dit / [r]eject? ").strip().lower() or 'r')[0]
            if choice in 'aer':
                break
        if choice == 'r':
            decisions.append({'item': item['id'], 'decision': 'reject'})
            continue
        edits = {}
        if choice == 'e':
            for field in (('title', 'deadline', 'who') if item['action'] == 'create' else
                          ('deadline',) if item['action'] == 'reschedule' else ('text',)):
                value = ask(f"  {field} [{item.get(field) or ''}]: ").strip()
                if value:
                    edits[field] = None if value == '-' else value
        decisions.append({'item': item['id'], 'decision': 'accept', 'edits': edits})
    out('Accepting %d of %d items.' % (sum(d['decision'] == 'accept' for d in decisions), len(decisions)))
    return decisions


def main(argv=None):
    load_dotenv()
    parser = argparse.ArgumentParser(prog='alphaplan', description='One plan for people and AI agents.')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('serve', help='run the web server and API')
    sub.add_parser('mcp', help='run the MCP server (Streamable HTTP)')
    init = sub.add_parser('init', help='write the demo plan')
    init.add_argument('--force', action='store_true', help='overwrite an existing state file')
    sub.add_parser('me', help='who am I (by token)')
    listing = sub.add_parser('list', help='list tasks')
    listing.add_argument('--status')
    listing.add_argument('--project')
    queue = sub.add_parser('queue', help='tasks I may take now')
    queue.add_argument('--actor')
    show = sub.add_parser('show', help='show a task')
    show.add_argument('task')
    for name, field, help_text in (('take', 'plan', 'take a task with a short plan'),
                                   ('handoff', 'text', 'leave a note for the next session'),
                                   ('ask', 'text', 'ask the owner a question (task waits)'),
                                   ('answer', 'text', 'answer a question (owner)'),
                                   ('submit', 'text', 'hand in the result; include "Evidence: ..."'),
                                   ('comment', 'text', 'comment on a task'),
                                   ('return', 'text', 'return a submitted task with what to fix (owner)')):
        command = sub.add_parser(name, help=help_text)
        command.add_argument('task')
        command.add_argument(field)
    accept = sub.add_parser('accept', help='accept the result and close the task (owner)')
    accept.add_argument('task')
    accept.add_argument('note', nargs='?', default='')
    release = sub.add_parser('release', help='give a task back to the queue')
    release.add_argument('task')
    add = sub.add_parser('add', help='create a task (owner)')
    add.add_argument('project')
    add.add_argument('title')
    add.add_argument('--deadline')
    add.add_argument('--who')
    add.add_argument('--risk', default='L1')
    propose = sub.add_parser('propose', help='propose changes from a JSON file ({"items": [...]})')
    propose.add_argument('file')
    sub.add_parser('proposals', help='list open proposals')
    decide = sub.add_parser('decide', help='review an open proposal line by line (owner)')
    decide.add_argument('proposal')
    grok = sub.add_parser('plan-with-grok', help='ask Grok for a draft plan, then review it line by line')
    grok.add_argument('goal')
    grok.add_argument('--no-review', action='store_true', help='only store the draft, decide later')
    weekly = sub.add_parser('weekly-review', help='ask Grok for a weekly review of the plan')
    weekly.add_argument('--no-review', action='store_true', help='only store the draft (for cron)')
    args = parser.parse_args(argv)

    try:
        return _run(args)
    except ApiError as error:
        print(f'error: {error}', file=sys.stderr)
        return 1


def _decide(proposal, ask=input):
    if proposal['items']:
        decisions = review_interactively(proposal, ask=ask)
    elif ask('No changes proposed. Mark as read? [y/N] ').strip().lower() in ('y', 'yes'):
        decisions = []
    else:
        print(f"{proposal['id']} stays open.")
        return 0
    result = api('POST', f"/api/proposals/{proposal['id']}/decide", {'decisions': decisions})['result']
    created = [item['result_task'] for item in result['items'] if item.get('result_task')]
    print(f"{result['id']}: {result['status']}" + (f"; created {', '.join(created)}" if created else ''))
    return 0


def _run(args):
    command = args.command
    if command == 'serve':
        from .server import main as serve
        serve()
        return 0
    if command == 'mcp':
        from .mcp_server import main as mcp_main
        mcp_main()
        return 0
    if command == 'init':
        from .config import load_settings
        from .demo import write_demo
        settings = load_settings()
        if settings.state_path.exists() and not args.force:
            print(f'{settings.state_path} exists; use --force to overwrite')
            return 1
        write_demo(settings.state_path, settings)
        print(f'Demo plan written to {settings.state_path}')
        return 0
    if command == 'me':
        print(json.dumps(api('GET', '/api/me'), indent=1))
        return 0
    if command == 'list':
        for task in api('GET', '/api/state')['tasks']:
            if (not args.status or task['status'] == args.status) and (not args.project or task['project'] == args.project):
                print(_line(task))
        return 0
    if command == 'queue':
        path = '/api/queue' + (f'?actor={args.actor}' if args.actor else '')
        tasks = api('GET', path)['tasks']
        for task in tasks:
            print(_line(task))
        if not tasks:
            print('Queue is empty.')
        return 0
    if command == 'show':
        print(json.dumps(api('GET', f'/api/tasks/{args.task}'), indent=1, ensure_ascii=False))
        return 0
    if command in ('take', 'handoff', 'ask', 'answer', 'submit', 'comment', 'return', 'accept', 'release'):
        text = getattr(args, 'plan', None) or getattr(args, 'text', None) or getattr(args, 'note', '') or ''
        result = api('POST', f'/api/tasks/{args.task}/{command}', {'text': text, 'plan': text})['result']
        print(_line(result) if 'status' in result else json.dumps(result, ensure_ascii=False))
        return 0
    if command == 'add':
        data = {'project': args.project, 'title': args.title, 'deadline': args.deadline, 'who': args.who,
                'risk': args.risk, 'via': 'cli'}
        print(_line(api('POST', '/api/tasks', data)['result']))
        return 0
    if command == 'propose':
        with open(args.file, encoding='utf-8') as handle:
            data = json.load(handle)
        data['via'] = 'cli'
        show_proposal(api('POST', '/api/proposals', data)['result'])
        return 0
    if command == 'proposals':
        open_items = [item for item in api('GET', '/api/state')['proposals'] if item['status'] == 'open']
        for proposal in open_items:
            show_proposal(proposal)
        if not open_items:
            print('No open proposals.')
        return 0
    if command == 'decide':
        proposal = next((item for item in api('GET', '/api/state')['proposals']
                         if item['id'] == args.proposal.upper()), None)
        if proposal is None or proposal['status'] != 'open':
            print(f'{args.proposal}: no such open proposal')
            return 1
        show_proposal(proposal)
        return _decide(proposal)
    if command in ('plan-with-grok', 'weekly-review'):
        path, data = ('/api/grok/plan', {'goal': args.goal}) if command == 'plan-with-grok' else ('/api/grok/review', {})
        proposal = api('POST', path, data)['result']
        show_proposal(proposal)
        if args.no_review:
            print(f"Stored as {proposal['id']}. Review it with: alphaplan decide {proposal['id']}")
            return 0
        return _decide(proposal)
    return 2


if __name__ == '__main__':
    sys.exit(main())
