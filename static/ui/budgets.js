import { el, formField, setBusy } from './dom.js';

const title = text => text.slice(0,1).toUpperCase() + text.slice(1);
const usd = value => value == null ? 'No estimate' : '$' + value;
const cap = value => value == null ? 'No limit' : usd(value);

function history(view) {
  const item = el('details', undefined, 'task-detail');
  item.append(el('summary', 'Monthly history'));
  const list = el('dl', undefined, 'proposal-meta');
  for (const month of view.months) {
    const parts = [month.tasks + (month.tasks === 1 ? ' task' : ' tasks')];
    if (month.usd != null) parts.push(usd(month.usd) + ' estimated');
    if (month.unpriced) parts.push(month.unpriced + ' unpriced');
    if (month.held) parts.push(month.held + ' reserved');
    if (month.input_tokens != null) parts.push(month.input_tokens + ' input and ' + month.output_tokens + ' output tokens reported');
    list.append(el('dt', month.month), el('dd', parts.join(' · ')));
  }
  item.append(list, el('p','Up to six UTC months. Unconfirmed costs keep their reservation until the monthly reset.', 'field-hint'));
  return item;
}

function selection(values, current) {
  const control = el('select');
  for (const [value,label] of values) control.add(new Option(label, value));
  control.value = current;
  return control;
}

function fields(...content) {
  const pair = el('div', undefined, 'sharing-defaults');
  pair.append(...content);
  return pair;
}

function budgetForm(ui, agent, view) {
  const settings = view.policy;
  const api = 'provider_usd' in settings && ({openai:'OpenAI', anthropic:'Claude'}[agent.kind] ||
    ui.state.hitch?.providers?.find(p => p.kind === agent.kind)?.name || agent.kind);
  const form = el('div', undefined, 'stack');
  const info = el('div', undefined, 'stack');
  const stats = el('dl', undefined, 'proposal-meta');
  function line(label, value) { stats.append(el('dt', label), el('dd', value)); }
  const current = view.months.find(row => row.month === view.month);
  const count = current?.tasks || 0;
  line('Tasks', settings.monthly_tasks == null ? String(count) : count + ' of ' + settings.monthly_tasks);
  if (api) {
    line('Profile estimate', usd(current?.usd) + (current?.unpriced ? ' · ' + current.unpriced + ' unpriced' : ''));
    line('All ' + api + ' profiles', usd(view.provider_total) + ' estimated for priced API tasks');
  }
  const month = new Date(view.month + '-01T00:00:00Z').toLocaleString(undefined, {timeZone:'UTC',month:'long',year:'numeric'});
  info.append(el('h3', month + ' · UTC'), stats);
  if (view.months.length) info.append(history(view));
  form.append(info);

  const tasks = el('input');
  Object.assign(tasks, {type:'number', min:0, max:1000000, step:1, inputMode:'numeric',
    value:settings.monthly_tasks ?? '', placeholder:'No limit'});
  form.append(formField('Monthly task limit', tasks,
    'All apps share this limit. Enter 0 to pause this profile. Failed or cancelled tasks count once dispatched.'));

  const amounts = {};
  if (api) {
    const costs = el('details', undefined, 'task-detail');
    costs.open = settings.input_rate != null || settings.provider_usd != null;
    const content = el('div', undefined, 'stack');
    function amount(name, label, placeholder) {
      const input = el('input');
      Object.assign(input, {inputMode:'decimal', value:settings[name] ?? '', placeholder});
      amounts[name] = input;
      return formField(label, input);
    }
    content.append(el('p', 'Enter the highest USD rates per million tokens across this profile’s models. Estimates begin when you add rates.', 'field-hint'),
      fields(amount('input_rate', 'Input rate', 'USD per million'), amount('output_rate', 'Output rate', 'USD per million')),
      fields(amount('monthly_usd', 'Profile budget in USD', 'No limit'), amount('provider_usd', 'All ' + api + ' profiles in USD', 'No limit')),
      el('p', 'Hitch reserves estimated input and the full output allowance. A shared budget blocks API profiles without rates. Set billing limits with the provider too.', 'alert-info'));
    costs.append(el('summary', 'Estimates and monthly budgets'), content);
    form.append(costs);
  } else {
    form.append(el('p', 'This connection has no reliable USD estimate. The task limit covers Hitch dispatches. An agent may make additional calls.', 'field-hint'));
  }

  const route = selection([['','Off'], ...view.routes.map(value => [value, title(value)])], settings.route);
  const tier = selection([['preferred','Preferred'],['backup','Backup']], settings.tier);
  const update = () => { tier.disabled = !route.value; };
  route.addEventListener('change', update);
  update();
  form.append(fields(formField('Route by task', route), formField('Priority', tier)),
    el('p', 'Apps can request this role explicitly. Hitch checks shared tools, recent failures and limits, then prefers the lowest estimate within each priority. Review every routed task before it runs.', 'field-hint'));

  const error = el('p', undefined, 'alert-error');
  error.setAttribute('role','alert');
  error.hidden = true;
  const warn = (text, control) => {
    error.textContent = text;
    error.hidden = false;
    error.scrollIntoView({block:'nearest'});
    control?.focus();
  };
  const save = ui.actionButton('Review changes', async button => {
    error.hidden = true;
    if (!tasks.reportValidity()) return;
    const policy = {monthly_tasks:tasks.value === '' ? null : tasks.valueAsNumber, route:route.value, tier:tier.value};
    for (const [name,input] of Object.entries(amounts)) {
      const value = input.value.trim();
      if (value && !/^[0-9]{1,6}(?:\.[0-9]{1,6})?$/.test(value)) {
        input.closest('details').open = true;
        return warn('Enter a USD amount under 1,000,000 with up to six decimal places.', input);
      }
      policy[name] = value || null;
    }
    if (api) {
      const priced = policy.input_rate || policy.output_rate || policy.monthly_usd;
      if (priced && !(Number(policy.input_rate) > 0 && Number(policy.output_rate) > 0)) {
        const missing = Number(policy.input_rate) > 0 ? amounts.output_rate : amounts.input_rate;
        missing.closest('details').open = true;
        return warn('Enter both positive rates to estimate usage or set a profile budget.', missing);
      }
    }
    if (Object.entries(policy).every(([name,value]) => value === settings[name])) {
      ui.closeSetup();
      return;
    }
    const rows = el('dl', undefined, 'proposal-meta');
    const add = (label, value) => rows.append(el('dt', label), el('dd', value));
    add('Monthly tasks', policy.monthly_tasks ?? 'No limit');
    if (api) {
      if (policy.input_rate) add('Per million', usd(policy.input_rate) + ' input · ' + usd(policy.output_rate) + ' output');
      else add('Cost estimates', 'Off');
      add('Profile budget', cap(policy.monthly_usd));
      add('All ' + api + ' profiles', cap(policy.provider_usd));
    }
    add('Routing', policy.route ? title(policy.route) + ' · ' + title(policy.tier) : 'Off');
    const notes = [rows, el('p','Applies to all apps using this profile. Pending agent requests may need a fresh submission. Tasks already running can finish.', 'field-hint')];
    if (api && policy.provider_usd !== settings.provider_usd) {
      notes.push(el('p','This changes the shared budget across every ' + api + ' API profile. A shared budget pauses profiles without rates.', 'alert-warning'));
    }
    if (!await ui.askConfirm({title:'Save settings for ' + agent.label + '?', bodyNodes:notes, confirmText:'Save settings'})) return;
    if (!form.isConnected) return;
    const restore = setBusy(button,true,'Saving…');
    try {
      await ui.ownerCall('set_agent_budget', {id:agent.id, revision:view.revision, policy, confirm:true});
      if (form.isConnected) ui.closeSetup();
      ui.showNotice('Saved usage and routing settings for ' + agent.label + '.', 'success');
    } catch (reason) {
      if (form.isConnected) warn(reason.message);
    } finally { restore(); }
  }, 'btn btn-primary');
  const footer = el('div', undefined, 'row-wrap');
  footer.append(save);
  form.append(error,footer);
  return form;
}

export function budgetButton(ui, agent) {
  return ui.actionButton('Usage and limits', async button => {
    const restore = setBusy(button,true,'Loading…');
    try {
      const view = await ui.ownerCall('agent_budget', {id:agent.id});
      if (document.querySelector('dialog[open]') || !ui.state.hitch?.agents.some(item => item.id === agent.id)) return;
      ui.showSetup('Usage · ' + agent.label, budgetForm(ui,agent,view)).dataset.connection = agent.id;
    } finally { restore(); }
  });
}
