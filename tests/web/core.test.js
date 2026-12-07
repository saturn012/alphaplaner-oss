'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../../web/core.js');

const XSS = '<img src=x onerror="alert(1)"><script>alert(2)</script>`${x}`\'"&';
const TODAY = '2030-05-10';

function demoState(text) {
  return {
    actors: [{ id: 'owner', name: 'Owner', role: 'owner' }, { id: 'grok', name: XSS, role: 'planner' }],
    projects: [{ id: 'ops', code: 'OPS', name: text, color: '#123456" onmouseover="x', description: text }],
    tasks: [{ id: 'OPS-1', project: 'ops', title: text, description: text, status: 'review', deadline: '2030-05-01',
      who: 'any', depends_on: [], risk: 'L1', created_by: 'grok', accepted_by: 'owner', model: text, proposal: 'P-1',
      handoff: { text, at: '', actor: 'grok' }, question: { text, actor: 'grok', answer: text, answered_by: 'owner' },
      submission: { text, evidence: text, actor: 'grok', round: 1 }, comments: [{ actor: 'grok', text, at: '' }] }],
    proposals: [{ id: 'P-1', kind: 'plan', goal: text, summary: text, author: 'grok', via: 'grok-planner', model: text,
      status: 'open', risks: [text], questions: [text], items: [
        { id: 'i1', action: 'create', project: 'ops', title: text, deadline: null, risk: 'L1', who: text, depends_on: [text], reason: text, status: 'pending' },
        { id: 'i2', action: 'comment', task: 'OPS-1', text: text + '</textarea><b>', reason: text, status: 'pending' }] }],
    activity: [{ at: '', actor: 'grok', action: 'task.create', task: 'OPS-1', text }],
  };
}

function assertInert(markup) {
  const text = String(markup);
  assert.ok(!text.includes('<img'), 'raw <img> leaked');
  assert.ok(!text.includes('<script'), 'raw <script> leaked');
  assert.ok(!text.includes('</textarea><b>'), 'textarea breakout leaked');
  assert.ok(!/onerror="|onmouseover="/.test(text), 'event handler attribute leaked');
  assert.ok(text.includes('&lt;img src=x onerror=&quot;alert(1)&quot;&gt;'), 'text should be shown escaped');
}

test('escapeHtml escapes every special character', () => {
  assert.equal(C.escapeHtml(`<>&"'\``), '&lt;&gt;&amp;&quot;&#39;&#96;');
  assert.equal(C.escapeHtml(null), '');
});

test('html`` escapes values but keeps nested fragments', () => {
  const inner = C.html`<b>${'<i>'}</b>`;
  assert.equal(String(C.html`<p>${inner}${['<', '>']}${false}${null}</p>`), '<p><b>&lt;i&gt;</b>&lt;&gt;</p>');
});

test('task text cannot inject markup in any view (XSS regression)', () => {
  const state = demoState(XSS);
  for (const role of ['owner', 'planner']) {
    assertInert(C.taskDetail(state, state.tasks[0], TODAY, role));
    assertInert(C.proposalDetail(state, state.proposals[0], role));
  }
  assertInert(C.planView(state, TODAY, true));
  assertInert(C.inboxView(state, TODAY));
  assertInert(C.proposalsView(state));
  assertInert(C.activityView(state));
});

test('provenance shows the proposing agent and the accepting human', () => {
  const state = demoState('Plain title');
  state.actors[1].name = 'Grok';
  const markup = String(C.taskDetail(state, state.tasks[0], TODAY, 'owner'));
  assert.match(markup, /proposed by Grok \(Plain title\)/);
  assert.match(markup, /accepted by Owner/);
  assert.match(String(C.taskRow(state, state.tasks[0], TODAY)), /by Grok/);
});

test('owner-only actions are hidden from a planner', () => {
  const state = demoState('t');
  const owner = String(C.taskDetail(state, state.tasks[0], TODAY, 'owner'));
  const planner = String(C.taskDetail(state, state.tasks[0], TODAY, 'planner'));
  assert.match(owner, /data-action="accept"/);
  assert.doesNotMatch(planner, /data-action="(accept|delete|return)"/);
  assert.doesNotMatch(String(C.proposalDetail(state, state.proposals[0], 'planner')), /Apply checked lines/);
});

test('dueLabel', () => {
  assert.equal(C.dueLabel('2030-05-08', TODAY), 'overdue 2d');
  assert.equal(C.dueLabel(TODAY, TODAY), 'due today');
  assert.equal(C.dueLabel('2030-05-11', TODAY), 'due tomorrow');
  assert.equal(C.dueLabel('2030-05-20', TODAY), 'due in 10d');
});

test('decisionsFrom sends only real edits and rejects unchecked lines', () => {
  const proposal = { items: [{ id: 'i1', title: 'A', deadline: null, who: null }, { id: 'i2', title: 'B' }] };
  const decisions = C.decisionsFrom(proposal, { i1: { accept: true, title: 'A2', deadline: '', who: '' }, i2: { accept: false } });
  assert.deepEqual(decisions, [{ item: 'i1', decision: 'accept', edits: { title: 'A2' } }, { item: 'i2', decision: 'reject' }]);
});

test('proposal review shows and edits the description of a new task', () => {
  const state = { actors: [], tasks: [], projects: [] };
  const proposal = { id: 'P-9', kind: 'plan', status: 'open', author: 'grok', via: 'grok-planner', items: [
    { id: 'i1', action: 'create', status: 'pending', project: 'ops', title: 'T', description: 'Pay <b>the</b> invoice', risk: 'L1' }] };
  const out = String(C.proposalDetail(state, proposal, 'owner'));
  assert.match(out, /name="description"[^>]*>Pay &lt;b&gt;the&lt;\/b&gt; invoice<\/textarea>/);
  const decisions = C.decisionsFrom(proposal.items.length ? proposal : null, { i1: { accept: true, title: 'T', description: 'Pay it' } });
  assert.deepEqual(decisions[0].edits, { description: 'Pay it' });
});

test('a weekly review without changes offers only "Mark as read"', () => {
  const proposal = { id: 'P-8', kind: 'review', status: 'open', author: 'grok', via: 'grok-review', items: [], summary: 'All on track.' };
  const out = String(C.proposalDetail({ actors: [], tasks: [], projects: [] }, proposal, 'owner'));
  assert.match(out, /Mark as read/);
  assert.doesNotMatch(out, /Reject all|Apply checked lines/);
});
