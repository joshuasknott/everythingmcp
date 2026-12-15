import { byId, el, glyph, makeIcon, setBusy, asObject } from './dom.js';
import { connectionForm, localEndpoint } from './connection-forms.js';
import { openMapping } from './mappings.js';
import { budgetButton } from './budgets.js';
import { toolHint, toolTitle } from './sharing.js';

const types = {
  docker_acp: 'Offline ACP in Docker',
  acp: 'ACP agent', anthropic: 'Claude Messages', openai: 'OpenAI Responses', local_chat: 'Local model',
  http: 'MCP over HTTP', stdio: 'MCP over stdio', local: 'Local command', demo: 'Simulation',
  skill: 'Agent Skill', bundle: 'MCP desktop extension', openapi: 'API', webhook: 'Outgoing webhook'
};
const demoProfiles = [
  {id:'preview-code', label:'Code review', kind:'acp', model:'', models:[], supports_tools:true},
  {id:'preview-claude', label:'Claude for work', kind:'anthropic', model:'', models:[], supports_tools:false}
];
const demoTools = [{
  id:'preview-browser', source_id:'preview-web', label:'Test browser', name:'test_checkout', kind:'stdio',
  description:'Check the saved card flow on a test site.',
  input_schema:{type:'object',properties:{saved_card:{type:'boolean'}},additionalProperties:false}
}];
export const previewCatalogue = {enabled:true, agents:demoProfiles, tools:demoTools, tasks:[]};

// A user-chosen label cannot verify the identity of a local ACP executable.
// Use brand marks only for fixed examples and known API connectors.
const exampleIcons = new Map([
  ['Antigravity (demo)', 'antigravity'], ['Devin (demo)', 'devin'], ['Claude (demo)', 'claude']
]);
export function agentIcon(agent) {
  const logo = agent.kind === 'anthropic' ? 'claude' : agent.kind === 'demo' ? exampleIcons.get(agent.label) : '';
  return logo ? makeIcon('/ui/assets/' + logo + '.svg') : glyph(agent.kind === 'local_chat' ? 'laptop' : 'agents');
}

export function setupDialog() {
  const dialog = byId('setup-dialog');
  const body = byId('setup-body');
  const heading = byId('setup-title');
  function clear() {
    body.replaceChildren();
    heading.textContent = '';
    delete dialog.dataset.grant;
    delete dialog.dataset.connection;
  }
  function closeSetup() {
    dialog.close();
    clear();
  }
  byId('setup-close').addEventListener('click', closeSetup);
  dialog.addEventListener('close', () => { if (!dialog.open) clear(); });
  function showSetup(title, content) {
    clear();
    heading.textContent = title;
    body.append(content);
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    body.querySelector('select,input,button,summary')?.focus({preventScroll: true});
    return dialog;
  }
  return {showSetup, closeSetup};
}

function titleBlock(label, caption, icon) {
  const title = el('div', undefined, 'connection-title');
  const summary = el('div');
  summary.append(el('h2', label), el('p', caption, 'field-hint'));
  title.append(icon, summary);
  return title;
}

function sharingState(ui, section, id) {
  const wrap = el('div', undefined, 'sharing-state');
  const grants = (ui.isPreview ? ui.state.previewGrants : ui.state.grants).filter(g =>
    !g.revoked && !g.expired && asObject(g.access)[section]?.[id]);
  if (!grants.length) {
    wrap.append(glyph('lock'), el('span', 'Private', 'field-hint'));
  } else {
    wrap.append(el('span', 'Shared with', 'field-hint'));
    for (const grant of grants) {
      wrap.append(ui.actionButton(grant.name, () => ui.revealEntry('access', 'grantId', grant.id), 'inline-action'));
    }
  }
  return wrap;
}

function probeMessage(role, {kind, port, endpoint}) {
  if (kind === 'docker_acp') return 'Start the configured image in a new offline container to check models. Hitch sends no prompt and removes the container afterwards.';
  if (kind === 'demo') return 'Check this example without contacting any services.';
  if (kind === 'acp') return 'This starts the local agent with its configured permissions and opens a session to check sign-in and advertised models. No prompt is sent.';
  if (kind === 'local_chat') return 'Request ' + localEndpoint(port, '/models') +
    ' with the saved local key if supplied. Confirm you trust the service on this port. No prompt is sent.';
  if (kind === 'a2a' && endpoint) return 'Check the public agent card at ' + new URL(endpoint).origin +
    '/.well-known/agent-card.json against the saved task endpoint. No token or task is sent.';
  if (role === 'agent' && endpoint) return 'Check the model catalogue for ' + endpoint +
    ' with the configured credential if supplied. No prompt is sent.';
  if (role === 'agent') return 'Contact the provider with the stored API key and check its model list. No text generation is requested.';
  if (kind === 'local') return 'Check that the executable is available. Hitch will not run it.';
  if (kind === 'http') return 'Contact the server with its configured credential and compare its tool definitions with the saved list.';
  return 'Start this MCP server with your user permissions and check that its tool definitions still match the saved list.';
}

function actionsFor(ui, connection, role) {
  const {state, actionButton, askConfirm, ownerCall, refreshOwnerData, showSetup, showNotice} = ui;
  const {id, kind, label} = connection;
  const actions = el('div', undefined, 'row-wrap');
  if (ui.isPreview) return actions;
  const exists = () => role === 'agent' ? state.hitch?.agents.some(p => p.id === id)
    : state.hitch?.tools.some(tool => tool.source_id === id);
  const probe = actionButton('Check connection', async button => {
    if (kind === 'local_chat' && !localEndpoint(connection.port)) {
      showNotice('The local server address is unavailable. Refresh Hitch and try again.', 'warn');
      return;
    }
    if (!await askConfirm({
      title: 'Check ' + label + '?',
      bodyNodes: [el('p', probeMessage(role, connection))],
      confirmText: 'Run check'
    }) || !exists()) return;
    const done = setBusy(button, true, 'Checking…');
    try {
      const status = await ownerCall('probe_' + role, {id, confirm:true});
      if (!exists()) return;
      const content = el('div', undefined, 'stack');
      content.append(el('p', status.message, status.ok ? 'alert-success' : 'alert-warning'));
      if (status.model) content.append(el('p', 'Current model · ' + status.model));
      if (status.models?.length) {
        content.append(el('h3', 'Models reported by the provider'),
          el('p', 'Only the models you allowed are shared with apps.', 'field-hint'),
          el('pre', status.models.join('\n'), 'proposal-body'));
      }
      if (status.auth_methods?.length) {
        content.append(el('h3', 'Sign-in methods'), el('pre', status.auth_methods.join('\n'), 'proposal-body'));
      }
      if (!status.ok) content.append(el('p', 'Check the connection and sign-in outside Hitch. If settings have changed, add a new connection and share it with the intended apps.', 'field-hint'));
      if (document.querySelector('dialog[open]')) showNotice(status.message, status.ok ? 'success' : 'warn');
      else showSetup('Check · ' + label, content).dataset.connection = id;
    } finally { done(); }
  });
  const remove = actionButton('Remove', async button => {
    const ids = role === 'agent' ? [id] : connection.tools.map(tool => tool.id);
    const affected = state.grants.filter(g => !g.revoked && !g.expired && ids.some(i =>
      asObject(g.access)[role === 'agent' ? 'agents' : 'tools']?.[i]));
    const nodes = [
      el('p', 'This removes the connection and its saved credentials. Affected apps and saved permissions lose access. Empty grants are revoked. Tasks already dispatched may still finish.')
    ];
    if (affected.length) nodes.push(el('strong', 'Affected apps'), el('p', affected.map(g => g.name).join(', ')));
    if (!await askConfirm({title:'Remove ' + label + '?', bodyNodes:nodes, confirmText:'Remove connection', danger:true}) || !exists()) return;
    const done = setBusy(button, true, 'Removing…');
    try {
      await ownerCall('remove_' + role, {id});
      await refreshOwnerData();
      showNotice('Removed ' + label + '.', 'success');
    } finally { done(); }
  }, 'btn btn-ghost btn-sm disconnect');
  actions.append(probe);
  if (role === 'agent') actions.append(budgetButton(ui, connection));
  actions.append(remove);
  return actions;
}

function renderAgent(ui, agent) {
  const card = el('article', undefined, 'connection');
  card.dataset.agentId = agent.id;
  const head = el('div', undefined, 'connection-head');
  const provider = ui.state.hitch?.providers?.find(p => p.kind === agent.kind);
  head.append(titleBlock(agent.label, types[agent.kind] || provider?.name || agent.kind, agentIcon(agent)), actionsFor(ui, agent, 'agent'));
  const description = el('dl', undefined, 'agent-spec');
  function add(title, value) {
    const pair = el('div');
    pair.append(el('dt', title, 'field-hint'), el('dd', value));
    description.append(pair);
  }
  const defaults = agent.model || (['acp','docker_acp'].includes(agent.kind) ? 'Agent default' : 'Provider default');
  if (agent.kind !== 'a2a') add('Default model', defaults);
  const limits = agent.limits;
  if (limits?.route) add('Route', limits.route + ' · ' + limits.tier);
  if (limits?.monthly_tasks != null) add('Monthly tasks', limits.monthly_tasks || 'Paused');
  if (agent.kind === 'local_chat') add('Server', localEndpoint(agent.port) || 'Address unavailable');
  if (agent.endpoint) add('Endpoint', agent.endpoint);
  if (agent.kind === 'a2a') add('A2A version', agent.protocol);
  if (agent.timeout) add('Timeout', agent.timeout + ' seconds');
  if (agent.max_output_tokens) add('Output limit', agent.max_output_tokens + ' tokens per request');
  if (agent.supports_tools) {
    const grants = ui.isPreview ? ui.state.previewGrants : ui.state.grants;
    const selected = new Set(grants.filter(g => !g.revoked && !g.expired)
      .flatMap(g => asObject(g.access).agent_tools?.[agent.id] || []));
    const tools = ui.state.hitch.tools.filter(tool => selected.has(tool.id));
    add('Shared tools', tools.map(tool => tool.label + ' / ' + tool.name).join(', ') || 'None');
  } else add('Shared tools', 'Unsupported');
  const others = agent.models.filter(id => id !== agent.model);
  if (others.length) add('Other models', others.join(', '));
  card.append(head, description, sharingState(ui, 'agents', agent.id));
  return card;
}

function renderSource(ui, source) {
  const card = el('article', undefined, 'connection');
  const head = el('div', undefined, 'connection-head');
  const counts = ['tool', 'resource', 'prompt'].map(type => {
    const count = source.tools.filter(t => (t.entry_type || 'tool') === type).length;
    return count ? count + ' ' + type + (count === 1 ? '' : 's') : '';
  }).filter(Boolean);
  const caption = (types[source.kind] || source.kind) + ' · ' + counts.join(', ');
  head.append(titleBlock(source.label, caption, glyph(source.kind === 'local' ? 'laptop' : 'server')), actionsFor(ui, source, 'source'));
  card.append(head);
  const skipped = ui.state.hitch?.skipped_tools?.[source.id];
  if (skipped?.count) {
    const reasons = {name:'Unsupported names', schema:'Incompatible schemas', definition:'Invalid definitions',
      header:'Invalid headers', policy:'Outside the supported read operations'};
    const report = Object.entries(reasons).filter(([key]) => skipped.reasons?.[key])
      .map(([key, title]) => title + ' (' + skipped.reasons[key] + ')').join(' · ');
    const summary = el('details', undefined, 'accordion-details');
    summary.append(el('summary', skipped.count + (skipped.count === 1 ? ' tool excluded' : ' tools excluded')),
      el('p', report + '. Only listed items can be shared.', 'field-hint'));
    card.append(summary);
  }
  if (source.tools.some(tool => tool.entry_type)) {
    card.append(el('p', 'Review server content before using it. Share resources and prompts individually in App access.', 'field-hint'));
  }
  if (ui.state.hitch?.configurable && ['http','stdio','openapi'].includes(source.kind) && source.tools.some(t => t.read_only)) {
    const mapping = el('div',undefined,'row-wrap');
    mapping.append(ui.actionButton('Map to account', () => openMapping(ui,source)),
      el('span', 'Use selected read-only tools in account search.', 'field-hint'));
    card.append(mapping);
  }
  const login = ui.state.hitch.tool_signins?.[source.id];
  if (login) {
    const summary = el('details', undefined, 'accordion-details');
    const renewal = login.renewable ? 'Automatic renewal' : 'No refresh token';
    const body = el('div', undefined, 'stack');
    body.append(el('p',login.issuer),el('p','Scopes · ' + (login.scope || 'Provider defaults')));
    if (login.expires) body.append(el('p','Current token expires ' + new Date(login.expires*1000).toLocaleString(), 'field-hint'));
    body.append(el('p','Use a new source for a different account or more permissions. To disconnect, remove this source and revoke access at the provider.', 'field-hint'));
    summary.append(el('summary', 'OAuth · ' + renewal),body);
    card.append(summary);
  }
  for (const tool of source.tools) {
    const row = el('div', undefined, 'tool-entry');
    row.dataset.toolId = tool.id;
    const info = el('div', undefined, 'row-between');
    info.append(el('h3', toolTitle(tool)), sharingState(ui, 'tools', tool.id));
    const schema = el('details', undefined, 'tool-schema');
    schema.append(el('summary', 'Input schema'));
    if (tool.upstream_name) schema.append(el('p', 'Hitch alias', 'field-hint'), el('code', tool.name));
    if (tool.entry_type) schema.append(el('code', tool.name));
    schema.append(el('pre', JSON.stringify(tool.input_schema, null, 2)));
    row.append(info);
    const hint = toolHint(tool);
    if (hint || !tool.entry_type) row.append(el('p', hint || 'This tool has no description.', 'field-hint'));
    row.append(schema);
    card.append(row);
  }
  return card;
}

export function demoSetup(ui) {
  const button = ui.actionButton('Set up checkout demo', async target => {
    if (!await ui.askConfirm({
      title:'Add the checkout example?',
      bodyNodes:[
        el('p','Add five sample accounts, three simulated agents and a browser tool. No external services are contacted.'),
        el('p','Existing grants stay the same. Choose which examples to share in App access.', 'field-hint')
      ],
      confirmText:'Add demo connections'
    })) return;
    const done = setBusy(target, true, 'Adding…');
    try {
      await ui.ownerCall('demo_setup');
      await ui.refreshOwnerData();
      ui.showNotice('Demo connections are ready. Use App access to create a grant for your app.', 'success');
    } finally { done(); }
  }, 'btn btn-secondary');
  button.prepend(glyph('add'));
  return button;
}

export function renderConnections(ui) {
  const {state, isPreview, showSetup, actionButton, setTab} = ui;
  const {hitch} = state;
  const profiles = hitch?.agents || [];
  const tools = hitch?.tools || [];
  const sources = new Map();
  for (const tool of tools) {
    if (!sources.has(tool.source_id)) {
      sources.set(tool.source_id, {id:tool.source_id, kind:tool.kind, label:tool.label, tools:[]});
    }
    sources.get(tool.source_id).tools.push(tool);
  }
  const inspect = byId('setup-dialog').dataset.connection;
  if (inspect && !(sources.has(inspect) || profiles.some(p => p.id === inspect))) ui.closeSetup();
  for (const [role, items, actionsId, listId] of [
    ['agent', profiles, 'agents-actions', 'agent-list'],
    ['source', [...sources.values()], 'tools-actions', 'source-list']
  ]) {
    const actions = byId(actionsId);
    const listing = byId(listId);
    actions.replaceChildren();
    listing.replaceChildren();
    if (!state.ownerToken && !isPreview) continue;
    const agents = role === 'agent';
    if (isPreview) {
      listing.append(el('p', 'These are examples. Open your local Hitch service to connect your own.', 'alert-info'));
    } else if (hitch?.configurable) {
      const label = agents ? 'Add agent' : 'Add tool';
      const button = actionButton(label, () => {
        showSetup(agents ? 'Add agent or provider' : 'Add tool or plugin', connectionForm(ui, role));
      }, 'btn btn-primary');
      button.prepend(glyph('add'));
      actions.append(actionButton(agents ? 'ACP registry' : 'MCP registry', () => ui.openDirectory(agents ? 'acp' : 'mcp')));
      if (!agents) actions.append(actionButton('Add from file', () => ui.openLibrary()));
      actions.append(button);
    } else if (hitch?.enabled && state.status?.demo) {
      if (profiles.length < 3 || !tools.length) actions.append(demoSetup(ui));
      listing.append(el('p', 'Demo mode uses simulated connections. Start Hitch in live mode for your own providers and tools.', 'field-hint'));
    } else {
      listing.append(el('p', 'Agent and tool setup is available only on a local, single-owner Hitch service.', 'alert-info'));
      continue;
    }
    if (!items.length) {
      const empty = el('div', undefined, 'empty-card');
      empty.append(glyph(agents ? 'agents' : 'tools'),
        el('h2', agents ? 'No agent profiles yet' : 'No tools connected yet'),
        el('p', agents ? 'Keep different logins separate with a profile for each. Choose a default agent and model for each app in App access.'
          : 'Connect a source once and choose which apps and agents can use each tool. Every tool starts private.'));
      listing.append(empty);
      continue;
    }
    if (!agents && tools.length > 5) {
      const search = el('input');
      search.type = 'search';
      search.placeholder = 'Find a tool or source';
      search.setAttribute('aria-label', search.placeholder);
      const empty = el('p', 'No matching tools. Try another name.', 'field-hint');
      empty.hidden = true;
      search.addEventListener('input', () => {
        const query = search.value.toLowerCase().trim();
        for (const card of listing.querySelectorAll('.connection')) {
          const matchesSource = card.querySelector('h2').textContent.toLowerCase().includes(query);
          for (const row of card.querySelectorAll('.tool-entry')) {
            row.hidden = !matchesSource && !row.querySelector('h3').textContent.toLowerCase().includes(query);
          }
          card.hidden = !card.querySelector('.tool-entry:not([hidden])');
        }
        empty.hidden = Boolean(listing.querySelector('.connection:not([hidden])'));
      });
      listing.append(search, empty);
    }
    const group = el('div', undefined, 'connections');
    for (const item of items) group.append(agents ? renderAgent(ui, item) : renderSource(ui, item));
    listing.append(group);
    if (!isPreview) {
      listing.append(actionButton('Choose app access', () => setTab('access'), 'inline-action'));
    }
  }
}
