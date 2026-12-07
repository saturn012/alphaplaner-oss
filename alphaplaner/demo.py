"""A made-up demo plan for "Acme Tea Co." with dates relative to today."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from . import plan
from .config import load_settings
from .store import atomic_write


def build_demo(settings, today=None):
    today = today or date.today()

    def day(offset):
        return (today + timedelta(days=offset)).isoformat()

    state = plan.blank_state()
    owner = next(iter(settings.owners()), None)
    coder = next((item for item in settings.actors if item.role == 'agent'), None)
    grok = settings.actor(settings.grok_actor) or next((item for item in settings.actors if item.role == 'planner'), None)
    if not (owner and coder and grok):
        return state
    settings = replace(settings, wip_limit=max(settings.wip_limit, 2))
    for item in ({'id': 'website', 'code': 'WEB', 'name': 'Website relaunch', 'color': '#4f7cff',
                  'description': 'New storefront for Acme Tea Co. before the spring sale.'},
                 {'id': 'launch', 'code': 'LCH', 'name': 'Spring tea launch', 'color': '#16a37f',
                  'description': 'Launch three new blends: pricing, copy, newsletter.'},
                 {'id': 'ops', 'code': 'OPS', 'name': 'Operations', 'color': '#e07b39',
                  'description': 'Shipping, suppliers and bookkeeping.'}):
        plan.create_project(state, owner, item, via='demo')

    def task(project, title, deadline=None, who=None, risk='L1', depends=None, description='', by=owner):
        return plan.new_task(state, settings, {'project': project, 'title': title, 'deadline': deadline, 'who': who,
                                               'risk': risk, 'depends_on': depends or [], 'description': description},
                             by.id, owner.id, 'demo')

    web1 = task('website', 'Pick a storefront theme', day(-3), risk='L0')
    plan.accept(state, owner, web1['id'], 'Going with the light theme.')
    web2 = task('website', 'Migrate product catalog to the new store', day(2), coder.id,
                description='Import 48 products from the old CSV export; keep URLs stable.', depends=[web1['id']])
    web3 = task('website', 'Add structured data for product pages', day(5), 'any', depends=[web2['id']])
    web4 = task('website', 'Fix broken links in the footer', day(-1), coder.id, risk='L0')
    launch1 = task('launch', 'Set prices for the three new blends', day(1),
                   description='Decision for the owner: margin target 60%.')
    drafted = plan.create_proposal(state, settings, grok, {
        'kind': 'plan', 'goal': 'Launch the spring blends', 'summary': 'Demo draft (written by hand, not by a model).',
        'items': [{'action': 'create', 'project': 'launch', 'title': 'Write product copy for the new blends',
                   'deadline': day(4), 'who': coder.id, 'depends_on': [launch1['id']],
                   'reason': 'Copy can start once prices are set.'}]}, via='grok-planner', mock=True,
        requested_by=owner.id)
    plan.decide_proposal(state, settings, owner, drafted['id'], [{'item': 'i1', 'decision': 'accept'}])
    launch2 = plan.find_task(state, drafted['items'][0]['result_task'])
    task('launch', 'Send the launch newsletter', day(9), risk='L2', depends=[launch2['id']])
    ops1 = task('ops', 'Compare two shipping providers', day(3), coder.id, risk='L0')
    task('ops', 'Close the quarter in the bookkeeping tool', day(-2))

    plan.take(state, settings, coder, web2['id'], 'Map CSV columns, import to staging, diff URLs.')
    plan.handoff(state, coder, web2['id'], 'Imported 31/48 products to staging. Next: variants and images. '
                                         'Mapping notes in docs/catalog-mapping.md.')
    plan.take(state, settings, coder, web4['id'], 'Crawl the footer, fix links, add a test.')
    plan.submit(state, settings, coder, web4['id'], 'Fixed 4 links in the footer and added a link check.\n'
                                                   'Evidence: tests/test_footer_links.py passes; commit 1a2b3c4')
    plan.comment(state, grok, launch1['id'], 'Competitors price similar blends at $14-18 per 100 g.')
    plan.comment(state, owner, web3['id'], 'Use JSON-LD, not microdata.')
    del web3, ops1
    plan.create_proposal(state, settings, grok, {
        'kind': 'review', 'goal': '', 'summary': 'Weekly review (demo, written by hand, not by a model): '
        'the footer fix waits for your review; bookkeeping is overdue.',
        'items': [{'action': 'reschedule', 'task': 'OPS-2', 'deadline': day(2), 'reason': 'Overdue by 2 days.'},
                  {'action': 'create', 'project': 'launch', 'title': 'Order sample packs for reviewers',
                   'deadline': day(6), 'risk': 'L1', 'reason': 'Reviews need samples before the newsletter.'}],
        'risks': ['The newsletter depends on copy that depends on prices: one late decision moves all three.'],
        'questions': ['Is the spring sale date fixed?']}, via='grok-review', model=None, mock=True,
        requested_by=owner.id)
    return state


def write_demo(path, settings=None):
    settings = settings or load_settings()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, build_demo(settings))
