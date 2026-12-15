import { el, formField, asList, asObject, setBusy } from './dom.js';

const permissions = {ask:'Ask every time', allow:'Allow'};
export function toolTitle(tool) {
  if (tool.entry_type === 'resource') return 'Resource · ' + tool.metadata.name + ' · ' + tool.name.slice(-6);
  if (tool.entry_type === 'prompt') return 'Prompt · ' + tool.metadata.name;
  if (tool.upstream_name) return tool.upstream_name + ' · ' + tool.name.slice(-6);
  return tool.name;
}
export function toolHint(tool) {
  if (tool.adapted_schema) return 'Object arguments only. ' + tool.description;
  if (!tool.entry_type) return tool.description;
  const description = tool.description?.split('\nServer description: ').slice(1).join(' ');
  return [tool.metadata.mimeType, description].filter(Boolean).join(' · ');
}
const toolLabel = tool => tool.label + ' / ' + toolTitle(tool);
const profileName = item => item.name ? toolLabel(item) : item.label;

export const hasAccess = access => Boolean(
  Object.keys(access?.agents || {}).length || Object.keys(access?.tools || {}).length
);

// There are two distinct checks. An app can access a tool, and it may
// separately pass that tool to one or more of its approved agent profiles.
export function sharingEditor(hitch, initial = {}) {
  const panel = el('div', undefined, 'sharing-editor stack');
  const agents = hitch?.enabled ? hitch.agents : [];
  const tools = hitch?.enabled ? hitch.tools : [];
  const choices = {agents:new Map(), tools:new Map()};
  const pairs = el('div', undefined, 'stack pair-editor');
  const defaults = el('div', undefined, 'stack sharing-defaults');
  const defaultAgent = el('select');
  const defaultModel = el('select');
  const pairInputs = new Map();
  panel.hidden = !agents.length && !tools.length;

  function choicesFor(items, key, title) {
    if (!items.length) return;
    const group = el('div', undefined, 'sharing-group');
    group.append(el('h3', title));
    if (key === 'tools' && items.some(item => item.entry_type)) {
      group.append(el('p', 'Allow lets the app request resources and prompts directly. Ask every time requires owner review through invoke_tool. Treat returned content as untrusted.', 'field-hint'));
    }
    if (items.length > 8) {
      const filter = el('input');
      filter.type = 'search';
      filter.placeholder = 'Filter ' + key;
      filter.setAttribute('aria-label', filter.placeholder);
      filter.addEventListener('input', () => {
        const needle = filter.value.trim().toLowerCase();
        for (const row of group.querySelectorAll('.sharing-choice')) {
          row.hidden = !row.querySelector('strong').textContent.toLowerCase().includes(needle);
        }
      });
      group.append(filter);
    }
    const rows = el('div', undefined, 'choice-rows');
    for (const item of items) {
      const option = el('select');
      option.setAttribute('aria-label', profileName(item) + ' access');
      option.add(new Option('No access', ''));
      for (const [value, text] of Object.entries(permissions)) {
        if (value === 'allow' && item.requires_review) continue;
        option.add(new Option(text, value));
      }
      const title = el('span');
      title.append(el('strong', profileName(item)));
      const hint = key === 'tools' ? toolHint(item) : (item.models.join(', ') || 'Agent default');
      if (hint) title.append(el('small', hint, 'field-hint'));
      const row = el('label', undefined, 'sharing-choice');
      row.append(title, option);
      rows.append(row);
      choices[key].set(item.id, option);
      option.addEventListener('change', () => update());
    }
    group.append(rows);
    panel.append(group);
  }

  function updateModels(selected) {
    defaultModel.replaceChildren(new Option('Use profile default', ''));
    const agent = agents.find(item => item.id === defaultAgent.value);
    for (const model of agent?.models || []) defaultModel.add(new Option(model, model));
    defaultModel.value = agent?.models.includes(selected) ? selected : '';
    defaultModel.disabled = !agent?.models.length;
  }

  function links() {
    const result = Object.create(null);
    for (const [agent, inputs] of pairInputs) {
      const selected = [...inputs].filter(([, control]) => control.checked).map(([id]) => id).sort();
      if (selected.length) result[agent] = selected;
    }
    return result;
  }

  function update(policy = null) {
    const selectedAgents = agents.filter(a => choices.agents.get(a.id).value);
    const selectedTools = tools.filter(t => !t.direct_only && choices.tools.get(t.id).value);
    const compatible = selectedAgents.filter(a => a.supports_tools);
    const selectedAgent = policy ? policy.default_agent : defaultAgent.value;
    const selectedModel = policy ? policy.default_model : defaultModel.value;
    const previous = policy ? policy.agent_tools || {} : links();
    defaults.hidden = !selectedAgents.length;
    defaultAgent.replaceChildren(new Option('Ask me to choose', ''));
    for (const a of selectedAgents) defaultAgent.add(new Option(a.label, a.id));
    defaultAgent.value = selectedAgents.some(a => a.id === selectedAgent) ? selectedAgent : '';
    updateModels(selectedModel);
    pairInputs.clear();
    pairs.replaceChildren();
    pairs.hidden = !selectedAgents.length || !selectedTools.length;
    if (pairs.hidden) return;
    pairs.append(el('h3', 'Agent tools'), el('p', compatible.length
      ? 'Choose which tools this app can pass to each agent. Tool approvals still apply.'
      : 'These profiles do not support delegated tools. The app can use selected tools directly.', 'field-hint'));
    for (const agent of compatible) {
      const inputs = new Map();
      pairInputs.set(agent.id, inputs);
      const box = el('fieldset', undefined, 'agent-shares');
      box.append(el('legend', agent.label));
      for (const tool of selectedTools) {
        const row = el('label', undefined, 'share-link');
        const input = el('input');
        input.type = 'checkbox';
        input.value = tool.id;
        input.setAttribute('aria-label', 'Share ' + toolLabel(tool) + ' with ' + agent.label);
        input.checked = previous[agent.id]?.includes(tool.id) || false;
        inputs.set(tool.id, input);
        row.append(input, el('span', toolLabel(tool)));
        box.append(row);
      }
      pairs.append(box);
    }
  }

  function apply(access = {}) {
    for (const section of ['agents','tools']) {
      for (const [id, control] of choices[section]) {
        control.value = access[section]?.[id] || '';
      }
    }
    update(access);
  }

  function read() {
    const enabled = group => Object.fromEntries(
      [...group].filter(([, option]) => option.value).map(([id, option]) => [id, option.value])
    );
    const value = {
      agents:enabled(choices.agents), tools:enabled(choices.tools), agent_tools:links(),
      default_agent:defaultAgent.value, default_model:defaultModel.value
    };
    return hasAccess(value) ? value : {};
  }

  panel.append(el('p', 'Ask every time sends each request to Activity for approval. Allow lets this app run tasks without another check. Both may send data or incur costs.', 'alert-info'));
  choicesFor(agents, 'agents', 'Agents');
  choicesFor(tools, 'tools', 'Tools');
  defaultAgent.addEventListener('change', () => updateModels(''));
  defaults.append(formField('Default agent', defaultAgent), formField('Default model', defaultModel));
  panel.append(pairs, defaults);
  apply(initial);
  return {panel, apply, read};
}

export function sharingSummary(hitch, access) {
  const box = el('div', undefined, 'sharing-summary');
  if (!hasAccess(access)) {
    box.append(el('p', 'No agents or tools shared.', 'field-hint'));
    return box;
  }
  const tools = new Map((hitch?.tools || []).map(tool => [tool.id, tool]));
  for (const item of [...hitch.agents, ...hitch.tools]) {
    const kind = item.name ? 'tools' : 'agents';
    const permission = access[kind]?.[item.id];
    if (!permission) continue;
    const row = el('div', undefined, 'shared-line');
    const main = el('span');
    main.append(el('strong', profileName(item)));
    if (item.id === access.default_agent) {
      const model = access.default_model || item.model || 'agent default';
      main.append(el('small', 'Default agent · ' + model, 'field-hint'));
    }
    const selected = (access.agent_tools?.[item.id] || []).map(id => tools.get(id)).filter(Boolean);
    if (selected.length) main.append(el('small', 'Can use ' + selected.map(toolLabel).join(', '), 'field-hint'));
    row.append(main, el('span', permissions[permission], permission === 'ask' ? 'pill pill-navy' : 'pill pill-warn'));
    box.append(row);
  }
  return box;
}

function policyDetails(ui, access, policy) {
  const nodes = [];
  if (policy?.accounts?.length) {
    nodes.push(el('h3', 'Accounts'));
    const accounts = el('div', undefined, 'grant-chips');
    for (const id of policy.accounts) {
      const item = ui.state.accounts.find(a => a.id === id);
      const limits = policy.restrictions[id];
      accounts.append(el('p', item.label + ' (' + item.identity + ')' +
        (limits?.length ? ' · only ' + limits.join(', ') : ''), 'account-chip'));
    }
    nodes.push(accounts, el('p', 'Operations · ' + (policy.permissions.join(', ') || 'None selected'), 'field-hint'));
  }
  nodes.push(sharingSummary(ui.state.hitch, access));
  return nodes;
}

// Keep the selected identities and tool relationships close to the final
// button, even when the owner has a long catalogue or a small screen.
export function draftSummary(ui, form, nameInput, read) {
  const card = el('section', undefined, 'draft-summary');
  const header = el('div', undefined, 'row-between');
  const name = el('strong');
  const counts = el('p', undefined, 'field-hint');
  counts.setAttribute('role', 'status');
  const details = el('div', undefined, 'stack');
  details.id = 'selected-grant-details';
  details.hidden = true;
  const toggle = el('button', undefined, 'inline-action');
  toggle.type = 'button';
  toggle.setAttribute('aria-controls', details.id);
  header.append(name, toggle);
  card.append(header, counts, details);

  function update() {
    const policy = read();
    const {accounts, access} = policy;
    const agents = Object.keys(access.agents || {});
    const tools = Object.keys(access.tools || {});
    card.hidden = !accounts.length && !agents.length && !tools.length;
    if (card.hidden) details.hidden = true;
    name.textContent = nameInput.value.trim() || 'Selected access';
    const label = (items, unit) => items.length + ' ' + unit + (items.length === 1 ? '' : 's');
    const text = [label(accounts,'account'), label(agents,'agent'), label(tools,'tool')].join(' · ');
    if (counts.textContent !== text) counts.textContent = text;
    toggle.textContent = details.hidden ? 'Show details' : 'Hide details';
    toggle.setAttribute('aria-expanded', String(!details.hidden));
    details.replaceChildren(...(details.hidden ? [] : policyDetails(ui, access, policy)));
  }
  toggle.addEventListener('click', () => { details.hidden = !details.hidden; update(); });
  form.addEventListener('change', update);
  form.addEventListener('input', event => { if (event.target.type === 'text') update(); });
  update();
  return card;
}

export function confirmAccess(ui, name, access, {editing = false, policy} = {}) {
  const nodes = policyDetails(ui, access, policy);
  if (hasAccess(access)) {
    const allowed = [...Object.values(access.agents), ...Object.values(access.tools)].includes('allow');
    const intro = allowed ? 'Items marked Allow can run without asking. ' : 'Each request will wait for your approval in Activity. ';
    nodes.push(el('p', intro + 'Requests can send data, incur charges or make changes. Any model allowed on the shared profiles can be selected.', 'alert-warning'));
  }
  if (editing) {
    nodes.push(el('p', 'New defaults apply to future requests. Changing permissions clears this app’s tasks and previews. Work already sent may finish. Account access stays the same.', 'field-hint'));
  } else {
    nodes.push(el('p', policy.duration ? 'Access expires in ' + policy.duration / 3600 + ' hours.' : 'Access lasts until revoked.', 'field-hint'));
  }
  return ui.askConfirm({
    title: editing ? 'Change access for ' + name + '?' : 'Share with ' + name + '?',
    bodyNodes:nodes,
    confirmText: editing ? 'Save changes' : 'Create grant'
  });
}

export function editAccess(ui, grant) {
  const {state, showSetup, closeSetup, ownerCall, refreshOwnerData, showNotice} = ui;
  const expected = asObject(grant.access);
  const editor = sharingEditor(state.hitch, expected);
  const body = el('form', undefined, 'stack');
  const error = el('p', undefined, 'alert-error');
  error.setAttribute('role', 'alert');
  error.hidden = true;
  const save = el('button', 'Review changes', 'btn btn-primary');
  save.type = 'submit';
  body.append(el('p', 'Update this app’s agents and tools. To change account permissions, revoke this grant and create a new one.', 'field-hint'),
    editor.panel, error, save);
  body.addEventListener('submit', async event => {
    event.preventDefault();
    error.hidden = true;
    const done = setBusy(save, true, 'Reviewing…');
    try {
      const access = editor.read();
      if (!hasAccess(access) && !asList(grant.accounts).length) {
        throw new Error('Choose at least one connection or revoke the grant.');
      }
      if (!await confirmAccess(ui, grant.name, access, {editing:true}) || !body.isConnected) return;
      const current = state.grants.find(g => g.id === grant.id && !g.revoked && !g.expired);
      if (!current || JSON.stringify(current.access) !== JSON.stringify(grant.access)) {
        throw new Error('This grant changed. Close and reopen App access to review its current permissions.');
      }
      save.textContent = 'Saving…';
      await ownerCall('set_access', {id:grant.id, access, expected_access:expected, confirm:true});
      if (body.isConnected) closeSetup();
      await refreshOwnerData();
      showNotice('Updated app access for ' + grant.name + '.', 'success');
    } catch (err) {
      if (!body.isConnected) return;
      error.textContent = err.message || 'Unable to save. Check the permissions and try again.';
      error.hidden = false;
      error.scrollIntoView({block:'nearest'});
    } finally { done(); }
  });
  showSetup('Edit access · ' + grant.name, body).dataset.grant = grant.id;
}
