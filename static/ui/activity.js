import { byId, el, formatDate, setBusy, sourceLink } from './dom.js';

const stateNames = {
  awaiting_approval: 'Needs approval', queued:'Queued', running:'Running', completed:'Completed',
  failed:'Failed', cancelled:'Cancelled', rejected:'Rejected', interrupted:'Interrupted', expired:'Expired'
};
const tones = {
  completed:'ok', queued:'navy', running:'navy', failed:'danger', interrupted:'warn', rejected:'warn'
};

function requestMeta(task, tasks) {
  const fields = el('dl', undefined, 'proposal-meta');
  function add(title, value) {
    if (value) fields.append(el('dt', title), el('dd', value));
  }
  const parent = tasks.find(t => t.id === task.parent);
  add('App', task.grant_name);
  add('Grant ID', task.grant_id);
  add('Destination', task.destination);
  add('Operation', task.operation);
  add('Agent', parent?.label);
  if (task.kind === 'agent') {
    add('Provider', task.provider);
    add('Model', task.model || 'Agent default');
    if (task.routing) add('Route', task.routing.route + ' · ' + task.routing.tier);
    if (task.estimate_usd) add('Initial estimate', '$' + task.estimate_usd + ' with the full output allowance');
    add('Tools', task.tools?.length ? task.tools.join(', ') : 'None from Hitch');
  } else if (parent?.model) add('Model', parent.model);
  add('Previous tasks', task.from_tasks?.join(', '));
  add('Parent task', task.parent);
  add('Task ID', task.id);
  if (task.state === 'awaiting_approval') {
    add('Review by', new Date(task.expires * 1000).toLocaleString());
    if (task.parent) add('Agent timeout', 'The agent can end this request sooner. Review while the task is running.');
  }
  return fields;
}

function payload(task, accounts) {
  const agent = task.kind === 'agent';
  const text = agent ? task.prompt : JSON.stringify(task.arguments, null, 2);
  const section = el('section', undefined, 'task-payload');
  if (task.sources?.length) {
    section.append(el('h3', 'Excerpts to share'));
    for (const source of task.sources) {
      const excerpt = el('article', undefined, 'source-review');
      const account = accounts.find(a => a.id === source.account_id);
      const origin = [source.account_label, account?.identity || source.account_id, source.provider, source.native_id];
      excerpt.append(el('strong', source.title), el('small', origin.join(' · '), 'field-hint'),
        el('p', source.excerpt));
      const link = sourceLink(source.url);
      if (link) excerpt.append(link);
      section.append(excerpt);
    }
  }
  section.append(el('h3', agent ? 'Full prompt and shared context' : 'Tool arguments'), el('pre', text, 'proposal-body'));
  return section;
}

async function decide(ui, task, decision, button) {
  const {state, askConfirm, ownerCall, refreshOwnerData, showNotice} = ui;
  const approve = decision === 'approve';
  const cancel = decision === 'cancel';
  const nodes = [requestMeta(task, state.hitch.tasks)];
  if (approve) {
    if (task.retry_of) {
      nodes.push(el('p', 'Retry of ' + task.retry_of + '. Confirm the original request had no side effects before approving another attempt.', 'alert-warning'));
    }
    let warning = 'Hitch will send these arguments to the tool. Check the destination, cost and possible changes before allowing the call.';
    if (task.kind === 'agent') {
      warning = 'Hitch will share this prompt and its context with the selected provider. Usage may be billed.';
      if (task.provider === 'acp') warning += ' The local agent can use its own tools and permissions.';
    }
    nodes.unshift(el('p', state.status.demo ? 'This simulation makes no external requests.' : warning, state.status.demo ? 'alert-info' : 'alert-warning'));
    nodes.push(payload(task, state.accounts));
  } else {
    nodes.push(el('p', cancel
      ? 'Hitch will stop this task and any tool calls it started. An external action already dispatched could still finish.'
      : 'The original app will receive a rejected result. No action will be dispatched for this request.'));
  }
  const title = (approve ? 'Approve ' : cancel ? 'Stop ' : 'Reject ') + task.label + '?';
  const accepted = await askConfirm({
    title, bodyNodes:nodes, danger:!approve, taskId:task.id,
    confirmText:approve ? 'Approve once' : cancel ? 'Stop task' : 'Confirm reject'
  });
  if (!accepted) return;
  const current = state.hitch?.tasks.find(t => t.id === task.id);
  if (!current || (cancel ? !['queued', 'running'].includes(current.state) : current.state !== 'awaiting_approval')) {
    showNotice('This task has changed. Check Activity for its latest status.', 'info');
    return;
  }
  const restore = setBusy(button, true, 'Updating…');
  try {
    const outcome = await ownerCall('task_decision', {id:task.id, decision});
    await refreshOwnerData();
    if (outcome.state === 'expired') showNotice('This request expired. Start a new request from the original app.', 'warn');
    else showNotice(approve ? 'Approved once. Follow the result in ' + task.grant_name + '.'
      : cancel ? 'Task cancelled.' : 'Request rejected.', approve ? 'success' : 'info');
  } finally { restore(); }
}

function approval(ui, task, tasks) {
  const item = el('article', undefined, 'proposal-card task-request');
  item.dataset.taskId = task.id;
  const head = el('div', undefined, 'row-wrap');
  const agent = task.kind === 'agent';
  head.append(el('span', agent ? 'Agent task' : 'Tool call', 'pill pill-navy'), el('h3', task.label));
  if (task.retry_of) head.append(el('span', 'Retry', 'pill pill-warn'));
  const body = el('details', undefined, 'task-detail');
  body.append(el('summary', agent ? 'Show full prompt' : 'Show arguments'), payload(task, ui.state.accounts));
  const controls = el('div', undefined, 'row-wrap');
  const review = ui.actionButton(agent ? 'Review task' : 'Review tool', btn => decide(ui, task, 'approve', btn), 'btn btn-primary');
  review.disabled = agent ? !task.prompt : task.arguments == null;
  const reject = ui.actionButton('Reject', btn => decide(ui, task, 'reject', btn), 'btn btn-danger-outline');
  controls.append(review, reject);
  item.append(head, requestMeta(task, tasks), body, controls);
  return item;
}

function taskEntry(ui, task, tasks) {
  const row = el('article', undefined, 'task-entry');
  row.dataset.taskId = task.id;
  const head = el('div', undefined, 'row-between');
  head.append(el('h3', task.label), el('span', stateNames[task.state] || task.state, 'pill pill-' + (tones[task.state] || 'neutral')));
  const info = [task.grant_name, task.model, formatDate(task.updated_at * 1000)].filter(Boolean).join(' · ');
  row.append(head, el('p', info, 'field-hint'));
  if (task.error) row.append(el('p', task.error, 'alert-error'));
  if (['interrupted','failed'].includes(task.state) && !task.parent) {
    row.append(el('p', 'Check whether the original action finished. A retry must be requested in the original app and approved again here.', 'field-hint'));
  }
  const detail = el('details', undefined, 'task-detail');
  detail.append(el('summary', 'Task details'), requestMeta(task, tasks));
  row.append(detail);
  if (task.state === 'running' || task.state === 'queued') {
    row.append(ui.actionButton('Cancel task', btn => decide(ui, task, 'cancel', btn), 'btn btn-danger-outline btn-sm'));
  }
  return row;
}

export function renderTasks(ui) {
  const pending = byId('pending-list');
  const listing = byId('task-list');
  const tasks = ui.state.hitch?.tasks || [];
  const active = tasks.filter(t => t.state !== 'awaiting_approval');
  const open = new Set([...document.querySelectorAll('[data-task-id]:has(details[open])')].map(node => node.dataset.taskId));
  pending.replaceChildren();
  listing.replaceChildren();
  if (active.length) {
    listing.append(el('h2', 'Tasks'), el('p', 'Open the original app for results and follow-ups.', 'field-hint'));
  }
  for (const task of tasks) {
    const review = task.state === 'awaiting_approval';
    const item = review ? approval(ui, task, tasks) : taskEntry(ui, task, tasks);
    if (open.has(task.id)) item.querySelector('details').open = true;
    (review ? pending : listing).append(item);
  }
}
