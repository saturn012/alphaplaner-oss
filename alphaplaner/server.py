"""HTTP API and web UI.

Every ``/api`` call except ``/api/health`` needs ``Authorization: Bearer <token>``;
the token decides the actor and its role (see ``actors.json``). The server binds
to 127.0.0.1 by default and refuses to start when no actor has a token, unless
``ALPHAPLANER_INSECURE_NO_AUTH=1`` is set for a throwaway local demo.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, g, jsonify, request, send_from_directory

from . import grok, plan
from .config import ROOT, load_settings
from .plan import PlanError
from .store import StateConflictError, StateLoadError, load_state_file, mutate_state_file

WEB_DIR = ROOT / 'web'
LOCAL_HOSTS = ('127.0.0.1', 'localhost', '::1')
TASK_ACTIONS = ('comment', 'take', 'handoff', 'ask', 'answer', 'submit', 'accept', 'return', 'release')


class AuthError(Exception):
    pass


def configured_tokens(settings):
    import os
    return [actor for actor in settings.actors if os.environ.get(actor.token_env)]


def create_app(settings=None, transport=None):
    settings = settings or load_settings()
    app = Flask(__name__, static_folder=None)
    app.config['ALPHAPLANER'] = settings
    app.config['MAX_CONTENT_LENGTH'] = 256 * 1024

    def current_actor():
        header = request.headers.get('Authorization', '')
        token = header[7:].strip() if header.startswith('Bearer ') else ''
        actor = settings.actor_for_token(token)
        if actor is None and settings.insecure_no_auth and urlsplit('//' + request.host).hostname in LOCAL_HOSTS:
            actor = settings.owners()[0]
        if actor is None:
            raise AuthError()
        return actor

    def read_state():
        return plan.normalize(load_state_file(settings.state_path))

    def expected_revision():
        value = request.headers.get('If-Match', '').strip().strip('"')
        return int(value) if value.isdigit() else None

    def change(operation, apply):
        holder = {}

        def mutation(state):
            state = plan.normalize(state)
            holder['result'] = apply(state)
            return state

        state = mutate_state_file(settings.state_path, mutation, expected_revision=expected_revision(),
                                  operation=operation, actor=g.actor.id)
        return jsonify({'ok': True, 'result': holder.get('result'), 'state_revision': state.get('state_revision', 0)})

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise PlanError('send a JSON object')
        return data

    @app.before_request
    def authenticate():
        if request.path.startswith('/api/') and request.path != '/api/health':
            g.actor = current_actor()

    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(AuthError)
    def unauthorized(_error):
        return jsonify({'error': 'unauthorized: send Authorization: Bearer <token>'}), 401

    @app.errorhandler(PlanError)
    def plan_error(error):
        return jsonify({'error': str(error)}), error.code

    @app.errorhandler(StateConflictError)
    def conflict(error):
        return jsonify({'error': f'stale view: {error}. Reload and try again.'}), 409

    @app.errorhandler(StateLoadError)
    def broken_state(error):
        return jsonify({'error': f'state file problem: {error}'}), 500

    @app.errorhandler(grok.GrokError)
    def grok_error(error):
        return jsonify({'error': str(error)}), 502

    @app.get('/')
    def index():
        return send_from_directory(WEB_DIR, 'index.html')

    @app.get('/<path:name>')
    def static_file(name):
        if name.startswith('api/') or not (WEB_DIR / name).is_file():
            return jsonify({'error': 'not found'}), 404
        return send_from_directory(WEB_DIR, name)

    @app.get('/api/health')
    def health():
        return jsonify({'ok': True})

    @app.get('/api/me')
    def me():
        return jsonify({'actor': g.actor.public(), 'can': sorted(a for a in plan.PERMISSIONS if plan.allowed(g.actor, a))})

    @app.get('/api/state')
    def state_view():
        plan.require(g.actor, 'read')
        state = read_state()
        state['activity'] = state['activity'][-200:]
        state.pop('audit_log', None)
        active = {actor.id for actor in configured_tokens(settings)}
        state['actors'] = [dict(actor.public(), active=actor.id in active) for actor in settings.actors]
        state['me'] = g.actor.public()
        state['grok'] = {'model': settings.xai_model, 'mock': settings.xai_mock,
                         'ready': bool(settings.xai_api_key) or settings.xai_mock,
                         'actor': settings.grok_actor}
        return jsonify(state)

    @app.get('/api/queue')
    def queue_view():
        plan.require(g.actor, 'read')
        actor_id = request.args.get('actor') or g.actor.id
        return jsonify({'actor': actor_id, 'tasks': plan.queue(read_state(), actor_id)})

    @app.get('/api/tasks/<task_id>')
    def task_view(task_id):
        plan.require(g.actor, 'read')
        state = read_state()
        task = plan.find_task(state, task_id)
        return jsonify(dict(task, blocked_by=plan.blocked_by(state, task)))

    @app.post('/api/projects')
    def project_create():
        data = body()
        return change('project.create', lambda state: plan.create_project(state, g.actor, data))

    @app.post('/api/tasks')
    def task_create():
        data = body()
        via = data.pop('via', 'api')
        return change('task.create', lambda state: plan.create_task(state, settings, g.actor, data, via))

    @app.patch('/api/tasks/<task_id>')
    def task_edit(task_id):
        data = body()
        return change('task.edit', lambda state: plan.edit_task(state, settings, g.actor, task_id, data))

    @app.delete('/api/tasks/<task_id>')
    def task_delete(task_id):
        return change('task.delete', lambda state: plan.delete_task(state, g.actor, task_id))

    @app.post('/api/tasks/<task_id>/<action>')
    def task_action(task_id, action):
        if action not in TASK_ACTIONS:
            return jsonify({'error': 'unknown action'}), 404
        data = body()
        text = data.get('text', '')
        handlers = {
            'comment': lambda state: plan.comment(state, g.actor, task_id, text),
            'take': lambda state: plan.take(state, settings, g.actor, task_id, data.get('plan', text)),
            'handoff': lambda state: plan.handoff(state, g.actor, task_id, text),
            'ask': lambda state: plan.ask(state, g.actor, task_id, text),
            'answer': lambda state: plan.answer(state, g.actor, task_id, text),
            'submit': lambda state: plan.submit(state, settings, g.actor, task_id, text),
            'accept': lambda state: plan.accept(state, g.actor, task_id, text),
            'return': lambda state: plan.return_task(state, g.actor, task_id, text),
            'release': lambda state: plan.release(state, g.actor, task_id),
        }
        return change('task.' + action, handlers[action])

    @app.post('/api/proposals')
    def proposal_create():
        data = body()
        via = data.get('via') if data.get('via') in ('mcp', 'cli', 'api') else 'api'
        return change('proposal.create', lambda state: plan.create_proposal(state, settings, g.actor, data, via))

    @app.post('/api/proposals/<proposal_id>/decide')
    def proposal_decide(proposal_id):
        data = body()
        return change('proposal.decide', lambda state: plan.decide_proposal(
            state, settings, g.actor, proposal_id, data.get('decisions')))

    def run_grok(mode):
        plan.require(g.actor, 'grok_run')
        data = body()
        author = settings.actor(settings.grok_actor)
        if author is None or author.role != 'planner':
            raise PlanError(f'actor "{settings.grok_actor}" with role planner is missing in actors.json', 500)
        goal = str(data.get('goal') or '')
        result = grok.draft(settings, read_state(), mode, goal, transport=transport)
        result.update(kind=mode, goal=goal)
        via = 'grok-planner' if mode == 'plan' else 'grok-review'
        return change('proposal.create', lambda state: plan.create_proposal(
            state, settings, author, result, via, model=settings.xai_model, mock=settings.xai_mock,
            requested_by=g.actor.id))

    @app.post('/api/grok/plan')
    def grok_plan():
        return run_grok('plan')

    @app.post('/api/grok/review')
    def grok_review():
        return run_grok('review')

    return app


def main():
    settings = load_settings()
    if not settings.insecure_no_auth and not configured_tokens(settings):
        names = ', '.join(actor.token_env for actor in settings.actors)
        raise SystemExit(f'No API token is set. Set at least one of: {names} (see .env.example), '
                         'or ALPHAPLANER_INSECURE_NO_AUTH=1 for a throwaway local demo.')
    values = [os.environ[actor.token_env] for actor in configured_tokens(settings)]
    if len(values) != len(set(values)):
        raise SystemExit('Two actors share the same API token. Give every actor its own token.')
    if settings.insecure_no_auth and settings.host not in ('127.0.0.1', 'localhost', '::1'):
        raise SystemExit('ALPHAPLANER_INSECURE_NO_AUTH=1 is only allowed on 127.0.0.1')
    if not Path(settings.state_path).exists():
        from .demo import write_demo
        write_demo(settings.state_path)
        print(f'Created a demo plan at {settings.state_path}')
    create_app(settings).run(host=settings.host, port=settings.port, debug=False)


if __name__ == '__main__':
    main()
