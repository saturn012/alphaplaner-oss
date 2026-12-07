/* AlphaPlaner web core: pure rendering helpers, no DOM access, no network.
 * Every value interpolated with html`...` is HTML-escaped; only fragments built
 * by html`...` itself (SafeHtml) are inserted as markup. Task text therefore can
 * never become markup. Loaded by the browser as a classic script and by Node tests. */
(function (root) {
  'use strict';

  class SafeHtml {
    constructor(text) { this.text = text; }
    toString() { return this.text; }
  }

  const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;' };
  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"'`]/g, (ch) => ESCAPES[ch]);
  }

  function piece(value) {
    if (value instanceof SafeHtml) return value.text;
    if (Array.isArray(value)) return value.map(piece).join('');
    if (value === false || value == null) return '';
    return escapeHtml(value);
  }

  function html(strings, ...values) {
    let out = strings[0];
    values.forEach((value, index) => { out += piece(value) + strings[index + 1]; });
    return new SafeHtml(out);
  }

  const STATUS_LABEL = { todo: 'To do', doing: 'In progress', waiting: 'Waiting for answer', review: 'Needs review', done: 'Done' };
  const VIA_LABEL = { 'grok-planner': 'Plan with Grok', 'grok-review': 'Weekly review', mcp: 'MCP', cli: 'CLI', ui: 'web', api: 'API', demo: 'demo' };

  function actorName(state, id) {
    if (!id) return 'owner';
    if (String(id).startsWith('rule:')) return 'auto-accept rule';
    const actor = (state.actors || []).find((item) => item.id === id);
    return actor ? actor.name : id;
  }

  function daysBetween(from, to) {
    return Math.round((Date.parse(to + 'T00:00:00Z') - Date.parse(from + 'T00:00:00Z')) / 86400000);
  }

  function dueLabel(deadline, today) {
    if (!deadline) return '';
    const days = daysBetween(today, deadline);
    if (days < 0) return `overdue ${-days}d`;
    if (days === 0) return 'due today';
    if (days === 1) return 'due tomorrow';
    return `due in ${days}d`;
  }

  function blockedBy(state, task) {
    const done = new Set(state.tasks.filter((item) => item.status === 'done').map((item) => item.id));
    return (task.depends_on || []).filter((id) => !done.has(id));
  }

  function provenance(state, task) {
    const parts = [];
    const author = actorName(state, task.created_by);
    if (task.created_by && task.accepted_by && task.created_by !== task.accepted_by) {
      parts.push(html`<span class="prov prov-agent">proposed by ${author}${task.model ? ` (${task.model})` : ''}</span>`);
      parts.push(html`<span class="prov">accepted by ${actorName(state, task.accepted_by)}</span>`);
    } else {
      parts.push(html`<span class="prov">created by ${author}</span>`);
    }
    if (task.proposal) parts.push(html`<span class="prov">from ${task.proposal}</span>`);
    if (task.assignee) parts.push(html`<span class="prov prov-agent">worked by ${actorName(state, task.assignee)}</span>`);
    if (task.done_by) parts.push(html`<span class="prov prov-done">closed by ${actorName(state, task.done_by)}</span>`);
    return parts;
  }

  function taskRow(state, task, today) {
    const waits = blockedBy(state, task);
    const due = dueLabel(task.deadline, today);
    const overdue = task.deadline && task.status !== 'done' && task.deadline < today;
    return html`<li class="task status-${task.status}" data-task="${task.id}">
      <button class="task-open" type="button" data-action="open-task" data-task="${task.id}">
        <span class="task-id">${task.id}</span>
        <span class="task-title">${task.title}</span>
      </button>
      <span class="chips">
        <span class="chip chip-${task.status}">${STATUS_LABEL[task.status] || task.status}</span>
        ${due && task.status !== 'done' ? html`<span class="chip ${overdue ? 'chip-overdue' : ''}">${due}</span>` : ''}
        ${task.who ? html`<span class="chip">for ${task.who === 'any' ? 'any agent' : actorName(state, task.who)}</span>` : ''}
        ${waits.length ? html`<span class="chip chip-blocked">after ${waits.join(', ')}</span>` : ''}
        ${task.created_by && task.created_by !== task.accepted_by ? html`<span class="chip chip-agent">by ${actorName(state, task.created_by)}</span>` : ''}
      </span>
    </li>`;
  }

  function projectSection(state, project, today, showDone) {
    const tasks = state.tasks.filter((task) => task.project === project.id && (showDone || task.status !== 'done'));
    const all = state.tasks.filter((task) => task.project === project.id);
    const done = all.filter((task) => task.status === 'done').length;
    return html`<section class="project" data-accent="${project.color}">
      <header class="project-head">
        <h2>${project.name}</h2>
        <span class="muted">${done}/${all.length} done</span>
      </header>
      ${project.description ? html`<p class="muted project-desc">${project.description}</p>` : ''}
      <ul class="tasks">${tasks.length ? tasks.map((task) => taskRow(state, task, today)) : html`<li class="empty">Nothing open.</li>`}</ul>
    </section>`;
  }

  function planView(state, today, showDone) {
    return html`${state.projects.map((project) => projectSection(state, project, today, showDone))}`;
  }

  function inboxView(state, today) {
    const review = state.tasks.filter((task) => task.status === 'review');
    const waiting = state.tasks.filter((task) => task.status === 'waiting');
    const proposals = (state.proposals || []).filter((item) => item.status === 'open');
    const overdue = state.tasks.filter((task) => task.status !== 'done' && task.deadline && task.deadline < today);
    const block = (title, items, empty) => html`<section class="project"><header class="project-head"><h2>${title}</h2>
      <span class="muted">${items.length}</span></header>
      <ul class="tasks">${items.length ? items : html`<li class="empty">${empty}</li>`}</ul></section>`;
    return html`
      ${block('Needs your review', review.map((task) => taskRow(state, task, today)), 'No submitted work.')}
      ${block('Questions from agents', waiting.map((task) => taskRow(state, task, today)), 'No open questions.')}
      ${block('Open proposals', proposals.map((item) => html`<li class="task"><button class="task-open" type="button" data-action="open-proposal" data-proposal="${item.id}">
          <span class="task-id">${item.id}</span><span class="task-title">${item.goal || item.summary || 'Proposal'}</span></button>
          <span class="chips"><span class="chip chip-agent">by ${actorName(state, item.author)}</span><span class="chip">${item.items.length} lines</span></span></li>`), 'No open proposals.')}
      ${block('Overdue', overdue.map((task) => taskRow(state, task, today)), 'Nothing overdue.')}`;
  }

  function comments(state, task) {
    if (!task.comments || !task.comments.length) return html`<p class="muted">No comments yet.</p>`;
    return html`<ul class="comments">${task.comments.map((item) => html`<li>
      <span class="comment-meta">${actorName(state, item.actor)}${item.accepted_by ? html` · accepted by ${actorName(state, item.accepted_by)}` : ''} · ${(item.at || '').slice(0, 16).replace('T', ' ')}</span>
      <span class="pre">${item.text}</span></li>`)}</ul>`;
  }

  function note(title, entry, state) {
    if (!entry) return '';
    return html`<div class="note"><div class="note-title">${title} · ${actorName(state, entry.actor)} · ${(entry.at || '').slice(0, 16).replace('T', ' ')}</div>
      <div class="pre">${entry.text}</div></div>`;
  }

  function taskDetail(state, task, today, role) {
    const owner = role === 'owner';
    const waits = blockedBy(state, task);
    const q = task.question;
    return html`<article class="detail">
      <p class="task-id">${task.id} · ${STATUS_LABEL[task.status] || task.status} · risk ${task.risk}</p>
      <h2 class="detail-title">${task.title}</h2>
      <p class="chips">${provenance(state, task)}</p>
      ${task.description ? html`<p class="pre">${task.description}</p>` : ''}
      <dl class="facts">
        <dt>Deadline</dt><dd>${task.deadline ? `${task.deadline} (${dueLabel(task.deadline, today)})` : '—'}</dd>
        <dt>Who may take it</dt><dd>${task.who ? (task.who === 'any' ? 'any agent' : actorName(state, task.who)) : 'owner (not open to agents)'}</dd>
        <dt>Depends on</dt><dd>${(task.depends_on || []).length ? task.depends_on.join(', ') + (waits.length ? ` (waiting for ${waits.join(', ')})` : ' (all done)') : '—'}</dd>
      </dl>
      ${note('Handoff note', task.handoff, state)}
      ${note('Previous handoff note', task.previous_handoff, state)}
      ${q ? html`<div class="note note-question"><div class="note-title">Question · ${actorName(state, q.actor)}</div><div class="pre">${q.text}</div>
        ${q.answer ? html`<div class="note-title">Answer · ${actorName(state, q.answered_by)}</div><div class="pre">${q.answer}</div>` : ''}</div>` : ''}
      ${task.submission ? html`<div class="note note-result"><div class="note-title">Result · ${actorName(state, task.submission.actor)} · round ${task.submission.round}</div>
        <div class="pre">${task.submission.text}</div><div class="evidence">Evidence: ${task.submission.evidence}</div></div>` : ''}
      <h3>Comments</h3>
      ${comments(state, task)}
      <form class="stack" data-form="comment" data-task="${task.id}">
        <textarea name="text" rows="2" maxlength="8000" required placeholder="Add a comment"></textarea>
        <div class="row"><button type="submit">Comment</button></div>
      </form>
      ${owner ? html`<div class="actions">
        ${task.status === 'review' ? html`<button type="button" class="primary" data-action="accept" data-task="${task.id}">Accept &amp; close</button>
          <button type="button" data-action="return" data-task="${task.id}">Return with notes</button>` : ''}
        ${task.status === 'waiting' ? html`<button type="button" class="primary" data-action="answer" data-task="${task.id}">Answer</button>` : ''}
        ${task.status === 'todo' ? html`<button type="button" data-action="accept" data-task="${task.id}">Mark done</button>` : ''}
        ${task.status === 'doing' || task.status === 'waiting' ? html`<button type="button" data-action="release" data-task="${task.id}">Release</button>` : ''}
        <button type="button" data-action="edit-task" data-task="${task.id}">Edit</button>
        <button type="button" class="danger" data-action="delete" data-task="${task.id}">Delete</button>
      </div>` : ''}
    </article>`;
  }

  function itemFields(item, editable) {
    const dis = editable ? '' : 'disabled';
    if (item.action === 'create') {
      return html`<label>Title <input name="title" value="${item.title || ''}" maxlength="200" ${new SafeHtml(dis)}></label>
        <div class="row">
          <label>Deadline <input name="deadline" type="date" value="${item.deadline || ''}" ${new SafeHtml(dis)}></label>
          <label>For <input name="who" value="${item.who || ''}" placeholder="owner" maxlength="32" ${new SafeHtml(dis)}></label>
        </div>
        <label>Description <textarea name="description" rows="2" maxlength="8000" ${new SafeHtml(dis)}>${item.description || ''}</textarea></label>
        <p class="muted">Project ${item.project} · risk ${item.risk}${(item.depends_on || []).length ? ` · after ${item.depends_on.join(', ')}` : ''}</p>`;
    }
    if (item.action === 'reschedule') {
      return html`<p>Move <b>${item.task}</b> to</p><label>Deadline <input name="deadline" type="date" value="${item.deadline || ''}" ${new SafeHtml(dis)}></label>`;
    }
    return html`<p>Comment on <b>${item.task}</b></p><label>Text <textarea name="text" rows="2" maxlength="2000" ${new SafeHtml(dis)}>${item.text || ''}</textarea></label>`;
  }

  const ITEM_LABEL = { create: 'New task', reschedule: 'Reschedule', comment: 'Comment' };

  function proposalDetail(state, proposal, role) {
    const open = proposal.status === 'open' && role === 'owner';
    return html`<article class="detail">
      <p class="task-id">${proposal.id} · ${proposal.kind === 'review' ? 'Weekly review' : 'Plan draft'} · ${proposal.status}</p>
      <h2 class="detail-title">${proposal.goal || (proposal.kind === 'review' ? 'Weekly review' : 'Proposal')}</h2>
      <p class="chips"><span class="prov prov-agent">proposed by ${actorName(state, proposal.author)}</span>
        <span class="prov">via ${VIA_LABEL[proposal.via] || proposal.via}</span>
        ${proposal.model ? html`<span class="prov">model ${proposal.model}</span>` : ''}
        ${proposal.mock ? html`<span class="prov prov-mock">mock, not a live model</span>` : ''}
        ${proposal.requested_by ? html`<span class="prov">asked by ${actorName(state, proposal.requested_by)}</span>` : ''}
        ${proposal.decided_by ? html`<span class="prov prov-done">decided by ${actorName(state, proposal.decided_by)}</span>` : ''}</p>
      ${proposal.summary ? html`<p class="pre">${proposal.summary}</p>` : ''}
      <form class="stack" data-form="decide" data-proposal="${proposal.id}">
        <ol class="items">${proposal.items.map((item) => html`<li class="item item-${item.status}" data-item="${item.id}">
          <label class="item-head"><input type="checkbox" name="accept" ${new SafeHtml(open ? 'checked' : 'disabled')} ${new SafeHtml(item.status === 'accepted' ? 'checked' : '')}>
            <span>${item.id} · ${ITEM_LABEL[item.action] || item.action}</span>
            ${item.status !== 'pending' ? html`<span class="chip">${item.status}${item.result_task ? ` → ${item.result_task}` : ''}${item.edited ? ' (edited)' : ''}</span>` : ''}</label>
          ${itemFields(item, open)}
          ${item.reason ? html`<p class="muted">Why: ${item.reason}</p>` : ''}
        </li>`)}</ol>
        ${(proposal.risks || []).length ? html`<h3>Risks</h3><ul class="plain">${proposal.risks.map((line) => html`<li>${line}</li>`)}</ul>` : ''}
        ${(proposal.questions || []).length ? html`<h3>Questions for you</h3><ul class="plain">${proposal.questions.map((line) => html`<li>${line}</li>`)}</ul>` : ''}
        ${open && !proposal.items.length ? html`<div class="actions"><button type="submit" class="primary">Mark as read</button></div>` : ''}
        ${open && proposal.items.length ? html`<div class="actions"><button type="submit" class="primary">Apply checked lines</button>
          <button type="button" data-action="reject-proposal" data-proposal="${proposal.id}">Reject all</button></div>` : ''}
      </form>
    </article>`;
  }

  function proposalsView(state) {
    const items = (state.proposals || []).slice().reverse();
    if (!items.length) return html`<p class="empty">No proposals yet. Try “Plan with Grok”.</p>`;
    return html`<section class="project"><ul class="tasks">${items.map((item) => html`<li class="task">
      <button class="task-open" type="button" data-action="open-proposal" data-proposal="${item.id}">
        <span class="task-id">${item.id}</span><span class="task-title">${item.goal || item.summary || 'Proposal'}</span></button>
      <span class="chips"><span class="chip chip-agent">by ${actorName(state, item.author)}</span>
        <span class="chip">${item.status}</span>${item.mock ? html`<span class="chip">mock</span>` : ''}</span></li>`)}</ul></section>`;
  }

  function activityView(state) {
    const items = (state.activity || []).slice().reverse().slice(0, 100);
    return html`<section class="project"><ul class="feed">${items.map((entry) => html`<li>
      <span class="comment-meta">${(entry.at || '').slice(0, 16).replace('T', ' ')} · ${actorName(state, entry.actor)} · ${entry.action}${entry.task ? ` · ${entry.task}` : ''}</span>
      ${entry.text ? html`<span class="pre">${entry.text}</span>` : ''}</li>`)}</ul></section>`;
  }

  /* Decisions for POST /api/proposals/<id>/decide from the review form values. */
  function decisionsFrom(proposal, rows) {
    return proposal.items.map((item) => {
      const row = rows[item.id] || {};
      if (!row.accept) return { item: item.id, decision: 'reject' };
      const edits = {};
      for (const field of ['title', 'description', 'deadline', 'who', 'text']) {
        if (!(field in row)) continue;
        const value = row[field] === '' ? null : row[field];
        if ((item[field] == null ? null : item[field]) !== value) edits[field] = value;
      }
      return { item: item.id, decision: 'accept', edits };
    });
  }

  const api = { SafeHtml, escapeHtml, html, dueLabel, blockedBy, actorName, taskRow, planView, inboxView,
    taskDetail, proposalDetail, proposalsView, activityView, decisionsFrom, STATUS_LABEL };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.APCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
