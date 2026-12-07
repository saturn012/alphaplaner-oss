/* AlphaPlaner web app: fetches the plan, renders it with APCore, sends actions to the API. */
(function () {
  'use strict';
  const C = window.APCore;
  const TOKEN_KEY = 'alphaplaner.token';
  const $ = (id) => document.getElementById(id);
  const ui = { tab: 'plan', state: null, panel: null };

  function today() {
    const now = new Date();
    return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }

  async function call(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = localStorage.getItem(TOKEN_KEY);
    if (token) headers.Authorization = 'Bearer ' + token;
    if (ui.state && method !== 'GET') headers['If-Match'] = String(ui.state.state_revision || 0);
    const response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (response.status === 401) { showLogin('Token not accepted.'); throw new Error('unauthorized'); }
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }

  function toast(text, bad) {
    const box = $('toast');
    box.textContent = text;
    box.className = 'toast' + (bad ? ' bad' : '');
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.hidden = true; }, 4000);
  }

  function showLogin(message) {
    $('login').hidden = false;
    $('toolbar').hidden = true;
    $('view').textContent = '';
    $('login-error').textContent = message || '';
    document.body.classList.add('signed-out');
  }

  function put(element, fragment) {
    element.innerHTML = String(fragment); // fragment is a C.html SafeHtml: every value in it is escaped
    element.querySelectorAll('[data-accent]').forEach((node) => {
      if (/^#[0-9a-fA-F]{6}$/.test(node.dataset.accent)) node.style.setProperty('--accent', node.dataset.accent);
    });
  }

  async function load() {
    if (!localStorage.getItem(TOKEN_KEY)) {
      try { ui.state = await call('GET', '/api/state'); } catch (error) { if (error.message !== 'unauthorized') showLogin(error.message); return; }
    } else {
      try { ui.state = await call('GET', '/api/state'); } catch (error) { if (error.message !== 'unauthorized') toast(error.message, true); return; }
    }
    $('login').hidden = true;
    $('toolbar').hidden = false;
    document.body.classList.remove('signed-out');
    render();
  }

  function render() {
    const state = ui.state;
    if (!state) return;
    const role = state.me.role;
    document.body.dataset.role = role;
    $('me').textContent = `${state.me.name} · ${role}`;
    const ready = state.grok.ready && role === 'owner';
    for (const id of ['grok-plan', 'grok-review']) {
      $(id).disabled = !ready;
      $(id).title = ready ? '' : (role !== 'owner' ? 'Only the owner can run Grok' : 'Set XAI_API_KEY (or XAI_MOCK=1) on the server');
    }
    $('new-task').hidden = role !== 'owner';
    $('grok-status').textContent = state.grok.ready ? `Grok: ${state.grok.model}${state.grok.mock ? ' (mock)' : ''}` : 'Grok: not configured';
    const inbox = state.tasks.filter((task) => task.status === 'review' || task.status === 'waiting').length
      + (state.proposals || []).filter((item) => item.status === 'open').length;
    $('inbox-count').textContent = inbox ? String(inbox) : '';
    document.querySelectorAll('.tab').forEach((tab) => tab.classList.toggle('active', tab.dataset.tab === ui.tab));
    const views = {
      plan: () => C.planView(state, today(), $('show-done').checked),
      inbox: () => C.inboxView(state, today()),
      proposals: () => C.proposalsView(state),
      activity: () => C.activityView(state),
    };
    put($('view'), views[ui.tab]());
    if (ui.panel) renderPanel();
  }

  function renderPanel() {
    const state = ui.state;
    let fragment = null;
    if (ui.panel.task) {
      const task = state.tasks.find((item) => item.id === ui.panel.task);
      if (task) fragment = C.taskDetail(state, task, today(), state.me.role);
    } else if (ui.panel.proposal) {
      const proposal = (state.proposals || []).find((item) => item.id === ui.panel.proposal);
      if (proposal) fragment = C.proposalDetail(state, proposal, state.me.role);
    }
    if (!fragment) { closePanel(); return; }
    put($('panel-body'), fragment);
    if (!$('panel').open) $('panel').showModal();
  }

  function openPanel(panel) { ui.panel = panel; renderPanel(); }
  function closePanel() { ui.panel = null; if ($('panel').open) $('panel').close(); }

  /* A small form dialog; resolves with field values or null on cancel. */
  function ask(title, fields, okLabel) {
    return new Promise((resolve) => {
      $('ask-title').textContent = title;
      $('ask-ok').textContent = okLabel || 'OK';
      $('ask-error').textContent = '';
      const box = $('ask-fields');
      box.textContent = '';
      for (const field of fields) {
        const label = document.createElement('label');
        label.textContent = field.label;
        let input;
        if (field.type === 'textarea') { input = document.createElement('textarea'); input.rows = field.rows || 3; }
        else if (field.type === 'select') {
          input = document.createElement('select');
          for (const [value, text] of field.options) {
            const option = document.createElement('option');
            option.value = value; option.textContent = text; input.appendChild(option);
          }
        } else { input = document.createElement('input'); input.type = field.type || 'text'; }
        input.name = field.name;
        input.value = field.value || '';
        if (field.required) input.required = true;
        if (field.placeholder) input.placeholder = field.placeholder;
        label.appendChild(input);
        box.appendChild(label);
      }
      const dialog = $('ask');
      const done = (value) => { dialog.close(); $('ask-form').onsubmit = null; resolve(value); };
      $('ask-form').onsubmit = (event) => {
        event.preventDefault();
        const values = {};
        new FormData($('ask-form')).forEach((value, key) => { values[key] = String(value).trim(); });
        done(values);
      };
      dialog.oncancel = () => done(null);
      ask.cancel = () => done(null);
      dialog.showModal();
      const first = box.querySelector('input, textarea, select');
      if (first) first.focus();
    });
  }

  async function act(method, path, body, message) {
    try {
      const result = await call(method, path, body);
      if (message) toast(message);
      await load();
      return result;
    } catch (error) {
      if (error.message !== 'unauthorized') toast(error.message, true);
      if (/stale view/.test(error.message)) await load();
      return null;
    }
  }

  async function runGrok(mode) {
    let body = {};
    if (mode === 'plan') {
      const values = await ask('Plan with Grok', [{ name: 'goal', label: 'Goal', type: 'textarea', required: true,
        placeholder: 'e.g. Launch the spring blends before the sale' }], 'Draft plan');
      if (!values) return;
      body = { goal: values.goal };
    }
    const button = $(mode === 'plan' ? 'grok-plan' : 'grok-review');
    button.disabled = true;
    button.classList.add('busy');
    toast(mode === 'plan' ? 'Grok is drafting a plan…' : 'Grok is reviewing the plan…');
    const result = await act('POST', `/api/grok/${mode}`, body, 'Draft ready. Nothing is in the plan until you apply it.');
    button.classList.remove('busy');
    button.disabled = false;
    if (result) { ui.tab = 'proposals'; render(); openPanel({ proposal: result.result.id }); }
  }

  function projectOptions() { return ui.state.projects.map((project) => [project.id, project.name]); }
  function whoOptions(current) {
    return [['', 'Owner (not open to agents)'], ['any', 'Any agent']].concat(
      ui.state.actors.filter((actor) => actor.role === 'agent' && (actor.active !== false || actor.id === current))
        .map((actor) => [actor.id, actor.active === false ? `${actor.name} (no token)` : actor.name]));
  }

  const actions = {
    'grok-plan': () => runGrok('plan'),
    'grok-review': () => runGrok('review'),
    'open-task': (node) => openPanel({ task: node.dataset.task }),
    'open-proposal': (node) => openPanel({ proposal: node.dataset.proposal }),
    'close-panel': () => closePanel(),
    'close-ask': () => ask.cancel && ask.cancel(),
    'new-task': async () => {
      const values = await ask('New task', [
        { name: 'project', label: 'Project', type: 'select', options: projectOptions() },
        { name: 'title', label: 'Title', required: true },
        { name: 'deadline', label: 'Deadline', type: 'date' },
        { name: 'who', label: 'Who may take it', type: 'select', options: whoOptions() },
        { name: 'risk', label: 'Risk', type: 'select', options: [['L1', 'L1 · normal'], ['L0', 'L0 · trivial'], ['L2', 'L2 · outward-facing']] }], 'Create');
      if (values) await act('POST', '/api/tasks', Object.assign(values, { via: 'ui' }), 'Task created.');
    },
    'edit-task': async (node) => {
      const task = ui.state.tasks.find((item) => item.id === node.dataset.task);
      const values = await ask(`Edit ${task.id}`, [
        { name: 'title', label: 'Title', value: task.title, required: true },
        { name: 'description', label: 'Description', type: 'textarea', value: task.description },
        { name: 'deadline', label: 'Deadline', type: 'date', value: task.deadline || '' },
        { name: 'who', label: 'Who may take it', type: 'select', options: whoOptions(task.who), value: task.who || '' }], 'Save');
      if (values) await act('PATCH', `/api/tasks/${task.id}`, values, 'Saved.');
    },
    accept: (node) => act('POST', `/api/tasks/${node.dataset.task}/accept`, { text: '' }, 'Closed.'),
    release: (node) => act('POST', `/api/tasks/${node.dataset.task}/release`, {}, 'Back in the queue.'),
    return: async (node) => {
      const values = await ask('Return with notes', [{ name: 'text', label: 'What to fix', type: 'textarea', required: true }], 'Return');
      if (values) await act('POST', `/api/tasks/${node.dataset.task}/return`, values, 'Returned to the agent.');
    },
    answer: async (node) => {
      const values = await ask('Answer the question', [{ name: 'text', label: 'Answer', type: 'textarea', required: true }], 'Answer');
      if (values) await act('POST', `/api/tasks/${node.dataset.task}/answer`, values, 'Answered.');
    },
    delete: async (node) => {
      const values = await ask(`Delete ${node.dataset.task}?`, [], 'Delete');
      if (values) { closePanel(); await act('DELETE', `/api/tasks/${node.dataset.task}`, undefined, 'Deleted.'); }
    },
    'reject-proposal': async (node) => {
      const proposal = ui.state.proposals.find((item) => item.id === node.dataset.proposal);
      await act('POST', `/api/proposals/${proposal.id}/decide`, { decisions: proposal.items.map((item) => ({ item: item.id, decision: 'reject' })) }, 'Rejected.');
    },
  };

  document.addEventListener('click', (event) => {
    const tab = event.target.closest('[data-tab]');
    if (tab) { ui.tab = tab.dataset.tab; render(); return; }
    const node = event.target.closest('[data-action]');
    if (node && actions[node.dataset.action]) { event.preventDefault(); actions[node.dataset.action](node); }
  });

  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (form.dataset.form === 'comment') {
      event.preventDefault();
      const text = form.elements.text.value.trim();
      if (text) await act('POST', `/api/tasks/${form.dataset.task}/comment`, { text }, 'Comment added.');
    } else if (form.dataset.form === 'decide') {
      event.preventDefault();
      const proposal = ui.state.proposals.find((item) => item.id === form.dataset.proposal);
      const rows = {};
      form.querySelectorAll('[data-item]').forEach((row) => {
        const values = { accept: row.querySelector('[name=accept]').checked };
        row.querySelectorAll('input[name]:not([type=checkbox]), textarea[name]').forEach((input) => { values[input.name] = input.value.trim(); });
        rows[row.dataset.item] = values;
      });
      const result = await act('POST', `/api/proposals/${proposal.id}/decide`, { decisions: C.decisionsFrom(proposal, rows) });
      if (result) toast(`${result.result.id}: ${result.result.status}`);
    }
  });

  $('login-form').addEventListener('submit', (event) => {
    event.preventDefault();
    localStorage.setItem(TOKEN_KEY, $('token').value.trim());
    $('token').value = '';
    load();
  });
  $('show-done').addEventListener('change', render);
  $('panel').addEventListener('close', () => { ui.panel = null; });
  load();
}());
