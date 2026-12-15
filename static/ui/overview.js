import { asList, asObject, byId, el, formatDate, glyph, makeIcon, setBusy } from './dom.js';
import { agentIcon, demoSetup } from './connections.js';

function setupGuide(ui, hasConnections) {
  const {state, actionButton, setTab} = ui;
  const guide = el('section', undefined, 'setup-guide');
  guide.append(el('h2', hasConnections ? 'Choose what to share' : 'Connect your first app'));
  const routes = el('div', undefined, 'row-wrap');
  if (!hasConnections) {
    const available = [['accounts', 'Add account']];
    if (state.hitch?.enabled) available.push(['agents', 'Add agent'], ['tools', 'Add tool']);
    guide.append(el('p', available.length > 1
      ? 'Start with any account, agent or tool. Then choose Connect app to share it.'
      : 'Add an account, then choose Connect app to share it.', 'muted'));
    for (const [key, title] of available) {
      const button = actionButton(title, () => {
        setTab(key);
        if (key === 'accounts') byId('connect-account').click();
        else byId(key + '-actions').querySelector('button.btn-primary')?.click();
      });
      button.prepend(glyph(key));
      routes.append(button);
    }
  } else {
    guide.append(el('p', 'Your connections are private. Sign in through your app or create a local grant to choose what it can use.', 'muted'));
    routes.append(actionButton('Connect app', () => byId('open-connect-ai').click(), 'btn btn-primary btn-sm'),
      actionButton('Create local grant', () => { setTab('access'); byId('access-connect-ai').click(); }));
  }
  guide.append(routes);
  return guide;
}

function accountHealth(ui, cell, account) {
  if (ui.isPreview) {
    cell.append(el('span', 'Sample', 'pill'));
    return;
  }
  const recent = ui.state.audit.find(e => e.account_id === account.id &&
    ['diagnostic', 'search', 'read'].includes(e.event) && e.outcome !== 'denied');
  const test = ui.actionButton(recent ? (recent.outcome === 'ok' ? 'Available' : 'Check again') : 'Check now', async button => {
    const reset = setBusy(button, true, 'Checking…');
    try {
      const result = await ui.ownerCall('diagnose', {id:account.id});
      await ui.refreshOwnerData(true);
      ui.showNotice(account.label + ' · ' + result.message, result.status === 'ok' ? 'success' : 'warn');
    } finally { reset(); }
  }, 'check-account ' + (!recent ? '' : recent.outcome === 'ok' ? 'check-ok' : 'check-warn'));
  test.title = 'Verify identity for ' + account.label;
  cell.append(test);
  if (recent) cell.append(el('small', formatDate(recent.at.replace(' ', 'T') + 'Z'), 'field-hint'));
}

function permissions(cell, section, item, grant, agents) {
  if (section === 'accounts') {
    const ops = grant.ids.has(item.id) ? grant.ops.filter(op => item.capabilities.includes(op)) : [];
    for (const op of ops) cell.append(el('span', ['reply','comment'].includes(op) ? 'Propose ' + op : op, 'matrix-op'));
    if (ops.length && grant.limits[item.id]) cell.append(el('small', 'Only ' + grant.limits[item.id].join(', '), 'field-hint'));
  } else {
    const access = grant.access;
    const rule = access[section]?.[item.id];
    if (rule) {
      cell.append(el('span', rule === 'ask' ? 'Ask every time' : 'Allow', rule === 'ask' ? 'pill pill-navy' : 'pill pill-warn'));
      if (section === 'agents' && item.id === access.default_agent) {
        cell.append(el('small', 'Default · ' + (access.default_model || item.model || 'Agent default'), 'field-hint'));
      } else if (section === 'tools') {
        const shared = agents.filter(a => access.agent_tools?.[a.id]?.includes(item.id));
        if (shared.length) cell.append(el('small', 'Shared with ' + shared.map(a => a.label).join(', '), 'field-hint'));
      }
    }
  }
  if (!cell.childElementCount) cell.append(el('span', 'No access', 'field-hint'));
}

function accessMatrix(ui, groups, grants, providerMeta) {
  const {state, actionButton, revealEntry} = ui;
  const section = el('section', undefined, 'stack');
  const header = el('div', undefined, 'row-between');
  header.append(el('h2', 'Access by app'));
  const filters = el('div', undefined, 'matrix-filters');
  filters.setAttribute('role', 'group');
  filters.setAttribute('aria-label', 'Show connections');
  const entries = Object.entries(groups).filter(([, items]) => items.length);
  if (!groups[state.overviewFilter]?.length) state.overviewFilter = entries[0][0];
  const scroll = el('div', undefined, 'matrix-wrap');
  scroll.tabIndex = 0;
  const table = el('table', undefined, 'access-matrix');
  const head = table.createTHead().insertRow();
  const kind = el('th');
  const status = el('th');
  head.append(kind, status);
  const columns = grants.map(g => ({
    ...g, ids:new Set(asList(g.accounts)), ops:asList(g.permissions), limits:asObject(g.restrictions),
    access:asObject(g.access)
  }));
  for (const g of columns) {
    const th = el('th');
    th.append(actionButton(g.name, () => revealEntry('access', 'grantId', g.id), 'matrix-link'));
    head.append(th);
  }

  const names = {accounts:'Accounts', agents:'Agents', tools:'Tools'};
  const body = table.createTBody();
  function display(key) {
    state.overviewFilter = key;
    for (const btn of filters.children) btn.setAttribute('aria-pressed', String(btn.dataset.category === key));
    kind.textContent = names[key];
    status.textContent = key === 'accounts' ? 'Last check' : 'Details';
    table.setAttribute('aria-label', names[key] + ' by app');
    body.replaceChildren();
    for (const item of groups[key]) {
      const row = body.insertRow();
      const th = el('th');
      th.scope = 'row';
      const identity = el('div', undefined, 'matrix-account');
      const title = el('div');
      const subtitle = key === 'accounts' ? item.identity : key === 'agents' ? (item.model || 'Agent default') : item.name;
      title.append(el('strong', item.label), el('small', subtitle, 'field-hint'));
      const icon = key === 'accounts' ? makeIcon(providerMeta(item.provider).icon) : key === 'agents' ? agentIcon(item) : glyph('tools');
      identity.append(icon, title);
      th.append(identity);
      row.append(th);
      const details = row.insertCell();
      if (key === 'accounts') accountHealth(ui, details, item);
      else details.append(actionButton(key === 'agents' ? 'View profile' : 'View tool',
        () => revealEntry(key, key === 'agents' ? 'agentId' : 'toolId', item.id), 'matrix-link'));
      for (const grant of columns) {
        const cell = row.insertCell();
        const values = el('div');
        permissions(values, key, item, grant, groups.agents);
        const link = actionButton(grant.name, () => revealEntry('access', 'grantId', grant.id), 'mobile-grant-link');
        cell.append(link, values);
      }
    }
  }
  if (entries.length > 1) {
    for (const [key, items] of entries) {
      const button = el('button', names[key] + ' ' + items.length);
      button.type = 'button';
      button.dataset.category = key;
      button.addEventListener('click', () => display(key));
      filters.append(button);
    }
    header.append(filters);
  }
  display(state.overviewFilter);
  scroll.append(table);
  section.append(header, scroll);
  return section;
}

export function overview(ui, providerMeta, pending) {
  const {state, isPreview, actionButton, revealEntry, setTab} = ui;
  const panel = byId('overview-content');
  const previousScroll = panel.querySelector('.matrix-wrap')?.scrollLeft || 0;
  panel.replaceChildren();
  byId('revoke-all').hidden = true;
  if (!isPreview && !state.ownerToken) {
    state.overviewFilter = '';
    return;
  }
  const groups = {
    accounts:isPreview ? state.previewAccounts : state.accounts,
    agents:state.hitch?.agents || [], tools:state.hitch?.tools || []
  };
  const grants = (isPreview ? state.previewGrants : state.grants).filter(g => !g.revoked && !g.expired);
  byId('revoke-all').hidden = isPreview || !grants.length;
  if (pending) panel.append(actionButton('Review pending actions (' + pending + ')', () => setTab('activity'), 'btn btn-primary'));
  const expiring = grants.filter(g => g.ends_at && g.ends_at * 1000 < Date.now() + 86400000);
  for (const g of expiring) panel.append(actionButton(g.name + ' expires ' + new Date(g.ends_at * 1000).toLocaleString(),
    () => revealEntry('access', 'grantId', g.id)));
  if (state.hitch?.enabled && state.status?.demo && (groups.agents.length < 3 || !groups.tools.length)) {
    const demo = el('div', undefined, 'demo-banner');
    const description = el('div', undefined, 'demo-banner-copy');
    description.append(el('h2', 'Try the checkout investigation'), el('p', 'Add sample inboxes, GitHub accounts, agents and a browser tool to test from your app.'));
    demo.append(description, demoSetup(ui));
    panel.append(demo);
  }
  const connected = Object.values(groups).some(items => items.length);
  if (!grants.length && !isPreview) panel.append(setupGuide(ui, connected));
  if (connected) {
    panel.append(accessMatrix(ui, groups, grants, providerMeta));
    if (previousScroll) panel.querySelector('.matrix-wrap').scrollLeft = previousScroll;
  }
  if (state.audit.length) {
    const recent = el('section', undefined, 'overview-activity');
    recent.append(el('h2', 'Recent activity'));
    for (const e of state.audit.slice(0, 4)) {
      const line = el('div');
      line.append(el('time', formatDate(e.at.replace(' ', 'T') + 'Z')), el('span', e.grant_name || 'Owner'),
        el('span', e.account_label || 'Hitch'), el('strong', e.event + ' · ' + e.outcome));
      recent.append(line);
    }
    panel.append(recent);
  }
}
