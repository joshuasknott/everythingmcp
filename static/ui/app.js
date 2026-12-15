import { openEvents } from './events.js';
import { openBuilder } from './api-builder.js';
import { openGallery } from './library.js';
import { openDirectory } from './directories.js';
import { openPortable } from './portable.js';
import { openExtension } from './extensions.js';
import { chooseApplication } from './oauth-apps.js';
import { sourceAccountForm } from './source-accounts.js';
import { renderTasks } from './activity.js';
import { sharingEditor, sharingSummary, hasAccess, confirmAccess, editAccess, draftSummary } from './sharing.js';
import { overview } from './overview.js';
import { clientHint, clientSetup, clientPicker, clientSnippets, openClientImport } from './client-setup.js';
import { setupDialog, renderConnections, previewCatalogue } from './connections.js';
import { byId, el, makeIcon, glyph, formatDate, setBusy, asList, asObject, sourceLink } from './dom.js';

(() => {
  const PROVIDERS = {
    gmail: { name: 'Gmail', icon: '/ui/assets/gmail.svg' },
    outlook: { name: 'Outlook', icon: '/ui/assets/outlook.svg' },
    github: { name: 'GitHub', icon: '/ui/assets/github.svg' },
    gcalendar: { name: 'Google Calendar', icon: '/ui/assets/calendar.svg' },
    gdrive: { name: 'Google Drive', icon: '/ui/assets/drive.svg' },
    onedrive: { name: 'OneDrive', icon: '/ui/assets/onedrive.svg' },
    teams: { name: 'Teams', icon: '/ui/assets/teams.svg' },
    gitlab: { name: 'GitLab', icon: '/ui/assets/gitlab.svg' },
    stripe: { name: 'Stripe', icon: '/ui/assets/stripe.svg' },
    slack: { name: 'Slack', icon: '/ui/assets/slack.svg' },
    notion: { name: 'Notion', icon: '/ui/assets/notion.svg' },
    dropbox: { name: 'Dropbox', icon: '/ui/assets/dropbox.svg' },
    linear: { name: 'Linear', icon: '/ui/assets/linear.svg' },
    figma: { name: 'Figma', icon: '/ui/assets/figma.svg' }
  };

  const PREVIEW_SAMPLES = {
    gmail: [['alex@acme.co', 'Work'], ['alex@gmail.com', 'Personal']],
    github: [['@acme-alex', 'Studio'], ['@alexchen', 'Personal']],
    outlook: [['alex@uni.edu', 'University'], ['alex@north.co', 'Consulting']],
    gcalendar: [['alex@acme.co', 'Work'], ['family@gmail.com', 'Family']],
    gdrive: [['alex@acme.co', 'Work'], ['archive@gmail.com', 'Archive']],
    slack: [['acme-studio', 'Studio'], ['design-club', 'Community']],
    notion: [['Acme workspace', 'Studio'], ['Alex’s workspace', 'Personal']],
    dropbox: [['alex@acme.co', 'Studio'], ['alex@gmail.com', 'Photos']],
    linear: [['acme-product', 'Product'], ['alex-labs', 'Side projects']],
    figma: [['alex@acme.co', 'Studio'], ['alex@north.co', 'Freelance']]
  };

  const INITIAL_PREVIEW_GRANTS = [
    {
      id: 'preview-codex',
      name: 'Codex CLI',
      accounts: ['preview-gmail-0', 'preview-github-0', 'preview-gcalendar-0'],
      permissions: ['search', 'read'],
      access: {agents:{'preview-claude':'ask'}, tools:{'preview-browser':'ask'}, default_agent:'preview-claude'},
      revoked: 0
    },
    {
      id: 'preview-claude',
      name: 'Claude Code',
      accounts: ['preview-gmail-0', 'preview-gdrive-0'],
      permissions: ['search', 'read'],
      access: {agents:{'preview-code':'ask'}, tools:{'preview-browser':'ask'}, agent_tools:{'preview-code':['preview-browser']}},
      revoked: 0
    },
    {
      id: 'preview-devin',
      name: 'Devin',
      accounts: ['preview-github-0'],
      permissions: ['search', 'read', 'comment'],
      revoked: 0
    }
  ];

  const isPreview = location.pathname === '/preview';
  const isConsolePath = location.pathname === '/console' || document.body.dataset.defaultTab === 'inbox';
  const endpointUrl = location.origin + '/mcp';

  for (const button of document.querySelectorAll('[data-icon]')) button.prepend(glyph(button.dataset.icon));

  function providerMeta(id) {
    return PROVIDERS[id] || { name: state.status?.catalog?.[id] || id || 'Provider', icon: '/ui/assets/brand.svg' };
  }

  class StaleSession extends Error {}

  const state = {
    activeTab: 'accounts',
    ownerToken: '',
    ownerEpoch: 0,
    ownerRequests: new AbortController(),
    status: null,
    readiness: null,
    accounts: [],
    grants: [],
    profiles: [],
    snapshotEpoch: 0,
    clientId: '',
    clientExpires: null,
    pending: [],
    hitch: isPreview ? previewCatalogue : null,
    audit: [],
    demoBannerDismissed: false,
    lastCreatedGrant: null,
    clientToken: '',
    clientAccounts: [],
    cursors: {},
    lastQuery: '',
    activeItemKey: '',
    clientEpoch: 0,
    searchEpoch: 0,
    detailEpoch: 0,
    previewAccounts: Object.entries(PREVIEW_SAMPLES).flatMap(([provider, entries]) =>
      entries.map(([identity, label], idx) => ({
        id: 'preview-' + provider + '-' + idx,
        provider,
        identity,
        label,
        mode: 'preview',
        capabilities: ['search', 'read'],
        custom: false
      }))
    ),
    previewGrants: INITIAL_PREVIEW_GRANTS.map(g => ({ ...g, accounts: [...g.accounts], permissions: [...g.permissions] })),
    activeAiTab: 'codex',
    selectedReadinessProvider: 'gmail'
  };

  /* -------------------- Persistent Unlock Gate Element -------------------- */
  // Keep exactly ONE #ownerToken and #loadOwner in the DOM so selectors stay unique.
  const unlockCard = el('section', undefined, 'unlock-card');
  unlockCard.id = 'owner-unlock-card';
  const unlockLeft = el('form', undefined, 'unlock-form');
  const diagram = el('div', undefined, 'lock-diagram');
  diagram.setAttribute('aria-hidden', 'true');
  for (const name of ['codex', 'brand', 'gmail', 'claude', 'github']) {
    const socket = el('span');
    socket.append(makeIcon('/ui/assets/' + name + '.svg'));
    diagram.append(socket);
  }
  unlockLeft.append(
    diagram,
    el('h1', 'Unlock Hitch'),
    el('p', 'Choose Copy owner token from the Hitch tray menu. If you started Hitch in a terminal, use the token you entered there.', 'muted')
  );
  const ownerField = el('label', undefined, 'field');
  ownerField.append(el('span', 'Owner token'));
  const ownerInputGroup = el('div', undefined, 'input-group');
  const ownerTokenInput = el('input');
  ownerTokenInput.id = 'ownerToken';
  ownerTokenInput.type = 'password';
  ownerTokenInput.autocomplete = 'off';
  ownerTokenInput.placeholder = 'Paste your owner token…';
  const toggleOwnerBtn = el('button', 'Show', 'btn btn-secondary btn-sm');
  toggleOwnerBtn.type = 'button';
  toggleOwnerBtn.addEventListener('click', () => {
    const show = ownerTokenInput.type === 'password';
    ownerTokenInput.type = show ? 'text' : 'password';
    toggleOwnerBtn.textContent = show ? 'Hide' : 'Show';
  });
  ownerInputGroup.append(ownerTokenInput, toggleOwnerBtn);
  ownerField.append(ownerInputGroup);

  const loadOwnerBtn = el('button', 'Unlock Hitch', 'btn btn-primary');
  loadOwnerBtn.id = 'loadOwner';
  loadOwnerBtn.type = 'submit';
  const inboxShortcut = el('button', 'Use a client grant instead', 'btn btn-ghost btn-sm');
  inboxShortcut.type = 'button';
  inboxShortcut.addEventListener('click', () => setTab('inbox'));
  const help = el('div', undefined, 'lock-help');
  help.append(glyph('lock'), el('span', 'Settings lock after 15 minutes of inactivity.'));
  unlockLeft.append(ownerField, loadOwnerBtn, help, inboxShortcut);
  unlockCard.append(unlockLeft);

  unlockLeft.addEventListener('submit', event => {
    event.preventDefault();
    runWithNotice(() => unlockOwner());
  });

  /* -------------------- Notice & Copy Helpers -------------------- */
  function showNotice(text, tone = 'info') {
    const box = byId('notice');
    const body = byId('notice-text');
    if (!text) {
      box.hidden = true;
      body.textContent = '';
      return;
    }
    box.className = 'notice-banner notice-' + tone;
    body.textContent = text;
    box.hidden = false;
  }

  function clearNotice() {
    showNotice('');
  }

  byId('notice-dismiss').addEventListener('click', clearNotice);

  async function copyText(text, captionEl, fallbackEl) {
    try {
      await navigator.clipboard.writeText(text);
      if (captionEl) captionEl.textContent = 'Copied';
      return true;
    } catch {
      if (fallbackEl) {
        const range = document.createRange();
        range.selectNodeContents(fallbackEl);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      }
      if (captionEl) captionEl.textContent = 'Selected';
      return false;
    }
  }

  async function runWithNotice(fn) {
    try {
      clearNotice();
      await fn();
    } catch (err) {
      if (!(err instanceof StaleSession)) {
        showNotice(err?.message || 'Request failed.', 'error');
      }
    }
  }

  /* -------------------- API Helpers -------------------- */
  async function ownerCall(op, payload = {}, credential = state.ownerToken) {
    if (!credential) throw new Error('Unlock Hitch with your owner token first.');
    const epoch = state.ownerEpoch;
    const response = await fetch('/api/owner/' + op, {
      signal: state.ownerRequests.signal,
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + credential
      },
      body: JSON.stringify(payload)
    });
    let body = {};
    try {
      body = await response.json();
    } catch {
      body = {};
    }
    if (epoch !== state.ownerEpoch) throw new StaleSession();
    if (!response.ok) {
      if (response.status === 401 && state.ownerToken && credential === state.ownerToken) {
        lockOwner(true);
      }
      throw new Error(body.error || 'Owner request failed.');
    }
    return body;
  }

  async function clientCall(op, payload = {}, signal) {
    const token = state.clientToken;
    const epoch = state.clientEpoch;
    if (!token) throw new Error('Connect a client grant first.');
    const response = await fetch('/api/' + op, {
      signal,
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token
      },
      body: JSON.stringify(payload)
    });
    let body = {};
    try {
      body = await response.json();
    } catch {
      body = {};
    }
    if (epoch !== state.clientEpoch || token !== state.clientToken) throw new StaleSession();
    if (!response.ok) {
      if (response.status === 401) clearClientSession(false);
      throw new Error(body.error || 'Client request failed.');
    }
    return body;
  }

  /* -------------------- Confirm Dialog -------------------- */
  const confirmDialog = byId('confirm-dialog');
  let confirmResolver = null;

  function askConfirm({ title, bodyNodes, confirmText, danger = false, proposalId, taskId }) {
    if (taskId) confirmDialog.dataset.taskId = taskId;
    if (proposalId) confirmDialog.dataset.proposalId = proposalId;
    byId('confirm-dialog-title').textContent = title;
    const body = byId('confirm-dialog-body');
    body.replaceChildren(...bodyNodes);
    const okBtn = byId('confirm-dialog-ok');
    okBtn.textContent = confirmText || 'Confirm';
    okBtn.className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
    return new Promise(resolve => {
      confirmResolver = resolve;
      confirmDialog.showModal();
      body.scrollTop = 0;
      byId('confirm-dialog-cancel').focus();
    });
  }

  function finishConfirm(result) {
    if (confirmDialog.open) confirmDialog.close();
    delete confirmDialog.dataset.proposalId;
    delete confirmDialog.dataset.taskId;
    byId('confirm-dialog-title').textContent = 'Confirm action';
    byId('confirm-dialog-ok').textContent = 'Confirm';
    byId('confirm-dialog-body').replaceChildren();
    const res = confirmResolver;
    confirmResolver = null;
    if (res) res(result);
  }

  byId('confirm-dialog-ok').addEventListener('click', () => finishConfirm(true));
  byId('confirm-dialog-cancel').addEventListener('click', () => finishConfirm(false));
  byId('confirm-dialog-close').addEventListener('click', () => finishConfirm(false));
  confirmDialog.addEventListener('cancel', event => {
    event.preventDefault();
    finishConfirm(false);
  });

  /* -------------------- Topbar & Chrome -------------------- */
  function renderTopbar() {
    document.body.classList.toggle('is-locked', !state.ownerToken && !isPreview);
    document.body.classList.toggle('is-preview', isPreview);
    byId('endpointUrl').textContent = endpointUrl;

    const modePill = byId('mode');
    const previewLink = byId('preview-nav-link');
    if (isPreview) {
      modePill.textContent = 'Sample data';
      modePill.className = 'pill pill-navy';
      previewLink.textContent = 'Exit preview';
      previewLink.href = '/';
    } else if (state.status) {
      if (state.status.demo) {
        modePill.textContent = 'Demo mode';
        modePill.className = 'pill pill-demo';
      } else if (state.status.live_writes) {
        modePill.textContent = 'Live writes on';
        modePill.className = 'pill pill-warn';
      } else {
        modePill.textContent = 'Read-only accounts';
        modePill.className = 'pill pill-ok';
      }
      previewLink.textContent = 'Preview';
      previewLink.href = '/preview';
    } else {
      modePill.textContent = 'MCP endpoint';
      modePill.className = 'pill pill-navy';
      previewLink.textContent = 'Preview';
      previewLink.href = '/preview';
    }

    previewLink.prepend(glyph('preview'));
    const chip = byId('owner-session-chip');
    chip.replaceChildren();
    if (isPreview) {
      chip.append(el('span', 'Preview', 'sr-only'));
    } else if (state.ownerToken) {
      const status = el('span', 'Owner unlocked', 'pill pill-ok');
      const lockBtn = el('button', 'Lock', 'btn btn-ghost btn-sm');
      lockBtn.type = 'button';
      lockBtn.addEventListener('click', () => {
        lockOwner(false);
        showNotice('Owner session locked and cleared from page memory.', 'info');
      });
      lockBtn.prepend(glyph('lock'));
      chip.append(status, lockBtn);
    } else {
      const status = el('span', 'Owner locked', 'pill pill-warn');
      const unlockBtn = el('button', 'Unlock', 'btn btn-secondary btn-sm');
      unlockBtn.type = 'button';
      unlockBtn.addEventListener('click', () => {
        if (state.activeTab === 'inbox') setTab('accounts');
        requestAnimationFrame(() => ownerTokenInput.focus());
      });
      unlockBtn.prepend(glyph('unlock'));
      chip.append(status, unlockBtn);
    }

    const pendingCount = state.pending.length + pendingTasks().length;
    const badge = byId('pending-badge');
    badge.textContent = String(pendingCount);
    badge.hidden = !state.ownerToken || pendingCount === 0;
  }

  function pendingTasks() {
    return (state.hitch?.tasks || []).filter(task => task.state === 'awaiting_approval');
  }

  /* -------------------- Tab routing -------------------- */
  const TAB_MAP = {
    overview: { btnId: 'tab-overview', panelId: 'panel-overview', unlockSlotId: 'overview-unlock-slot' },
    accounts: { btnId: 'tab-accounts', panelId: 'panel-accounts', unlockSlotId: 'accounts-unlock-slot' },
    agents: { btnId: 'tab-agents', panelId: 'panel-agents', unlockSlotId: 'agents-unlock-slot' },
    tools: { btnId: 'tab-tools', panelId: 'panel-tools', unlockSlotId: 'tools-unlock-slot' },
    access: { btnId: 'tab-access', panelId: 'panel-access', unlockSlotId: 'access-unlock-slot' },
    activity: { btnId: 'manage', panelId: 'panel-approvals', unlockSlotId: 'approvals-unlock-slot' },
    inbox: { btnId: 'inbox', panelId: 'panel-inbox', unlockSlotId: null }
  };

  function placeUnlockCard() {
    const slots = Object.values(TAB_MAP).map(tab => tab.unlockSlotId).filter(Boolean);
    for (const id of slots) byId(id).replaceChildren();

    if (isPreview) {
      const note = el('div', undefined, 'card stack');
      note.append(
        el('h2', 'Try approvals in demo mode'),
        el('p', 'Preview changes stay in this tab. Run hitch --demo for a working approval queue with synthetic data.', 'muted')
      );
      const goAccounts = el('button', 'Explore Accounts & App access preview', 'btn btn-primary');
      goAccounts.type = 'button';
      goAccounts.addEventListener('click', () => setTab('accounts'));
      const wrap = el('div', undefined, 'row-wrap');
      wrap.append(goAccounts);
      note.append(wrap);
      byId('approvals-unlock-slot').append(note);
      return;
    }

    if (state.ownerToken) return;
    const activeMeta = TAB_MAP[state.activeTab];
    if (activeMeta && activeMeta.unlockSlotId) {
      byId(activeMeta.unlockSlotId).append(unlockCard);
    }
  }

  function setTab(tabName, updateHash = true) {
    const resolved = Object.hasOwn(TAB_MAP, tabName) ? tabName : 'accounts';
    if (resolved !== state.activeTab && byId('notice').matches('.notice-info, .notice-success')) clearNotice();
    state.activeTab = resolved;
    document.title = byId(TAB_MAP[resolved].btnId).innerText.split('\n')[0] + ' · Hitch';

    for (const [key, cfg] of Object.entries(TAB_MAP)) {
      const selected = key === resolved;
      byId(cfg.btnId).setAttribute('aria-selected', selected ? 'true' : 'false');
      byId(cfg.btnId).tabIndex = selected ? 0 : -1;
      byId(cfg.panelId).hidden = !selected;
    }

    placeUnlockCard();

    if (updateHash) {
      window.scrollTo(0, 0);
      const targetHash = '#' + resolved;
      if (location.hash !== targetHash) {
        history.replaceState(null, '', targetHash);
      }
    }
  }

  const compactTabs = matchMedia('(max-width: 880px)');
  function reflectTabOrientation() {
    document.querySelector('.tabs-inner').setAttribute('aria-orientation', compactTabs.matches ? 'horizontal' : 'vertical');
  }
  reflectTabOrientation();
  compactTabs.addEventListener('change', reflectTabOrientation);

  for (const [key, cfg] of Object.entries(TAB_MAP)) {
    byId(cfg.btnId).addEventListener('click', () => setTab(key));
    byId(cfg.btnId).addEventListener('keydown', event => {
      const keys = Object.keys(TAB_MAP);
      const index = keys.indexOf(key);
      const next = { ArrowUp: index - 1, ArrowDown: index + 1, ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: keys.length - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      setTab(keys[(next + keys.length) % keys.length]);
      byId(TAB_MAP[state.activeTab].btnId).focus();
    });
  }

  /* -------------------- Owner Unlock / Refresh / Demo Quick-Start -------------------- */
  async function unlockOwner() {
    const cred = ownerTokenInput.value.trim();
    if (!cred) {
      ownerTokenInput.focus();
      throw new Error('Enter your owner token to unlock.');
    }
    const restore = setBusy(loadOwnerBtn, true, 'Unlocking…');
    try {
      const snapshot = await ownerCall('snapshot', {}, cred);
      state.ownerToken = cred;
      Object.assign(state, snapshot);
      state.ownerHeartbeat = Date.now();
      lastInteraction = Date.now();
      ownerTokenInput.value = '';
      ownerTokenInput.type = 'password';
      toggleOwnerBtn.textContent = 'Show';
      renderAll();
      watchOwner(state.ownerEpoch);
    } finally {
      restore();
    }
  }

  async function refreshOwnerData(quiet = false) {
    if (!state.ownerToken) return;
    const epoch = ++state.snapshotEpoch;
    const snapshot = await ownerCall('snapshot');
    if (epoch !== state.snapshotEpoch) return;
    const { grants, pending, accounts } = snapshot;
    const editing = byId('setup-dialog').dataset.grant;
    if (editing) {
      const current = grants.find(g => g.id === editing && !g.expired && !g.revoked);
      const before = state.grants.find(g => g.id === editing);
      if (!current || JSON.stringify(current.access) !== JSON.stringify(before?.access)) {
        if (confirmDialog.open) finishConfirm(false);
        ui.closeSetup();
        showNotice('App permissions changed. Review the latest grant before editing.', 'warn');
      }
    }
    const confirming = confirmDialog.dataset.proposalId;
    if (confirming && !pending.some(p => p.id === confirming)) finishConfirm(false);
    const taskId = confirmDialog.dataset.taskId;
    if (taskId) {
      const before = state.hitch?.tasks.find(t => t.id === taskId);
      const current = snapshot.hitch?.tasks.find(t => t.id === taskId);
      const active = current && ['running', 'queued'].includes(current.state);
      if (!before || !current || (before.state === 'awaiting_approval' ? current.state !== before.state : !active)) {
        finishConfirm(false);
      }
    }
    const changed = key => JSON.stringify(snapshot[key]) !== JSON.stringify(state[key]);
    const catalogueChanged = ['agents', 'tools', 'tool_signins', 'enabled', 'configurable'].some(key =>
      JSON.stringify(snapshot.hitch?.[key]) !== JSON.stringify(state.hitch?.[key]));
    const accessChanged = catalogueChanged || ['accounts', 'grants', 'profiles', 'status'].some(changed);
    const tasksChanged = JSON.stringify(snapshot.hitch?.tasks) !== JSON.stringify(state.hitch?.tasks);
    const activityChanged = changed('pending') || changed('audit') || tasksChanged ||
      JSON.stringify(snapshot.hitch?.events) !== JSON.stringify(state.hitch?.events);
    const newRequest = snapshot.hitch?.tasks.some(task =>
      task.state === 'awaiting_approval' && !pendingTasks().some(old => old.id === task.id));
    const newProposal = pending.some(p => !state.pending.some(old => old.id === p.id));
    Object.assign(state, snapshot);
    state.ownerHeartbeat = Date.now();
    if (state.clientId && (!grants.some(g => g.id === state.clientId && !g.revoked && !g.expired) ||
        state.clientAccounts.some(a => !accounts.some(other => other.id === a.id)))) clearClientSession(false);
    if (state.lastCreatedGrant) {
      const current = grants.find(g => g.id === state.lastCreatedGrant.id);
      if (!current || current.revoked || current.expired) state.lastCreatedGrant = null;
    }
    if (!quiet || accessChanged) renderAll();
    else if (activityChanged) {
      renderApprovals();
      renderTopbar();
      renderOverview();
    }
    if (quiet && (newProposal || newRequest) && state.activeTab !== 'activity') {
      showNotice('A new request needs your approval in Activity.', 'info');
    }
  }

  async function watchOwner(epoch) {
    while (epoch === state.ownerEpoch && state.ownerToken) {
      try {
        const { revision } = await ownerCall('watch', { revision: state.revision });
        state.ownerHeartbeat = Date.now();
        if (revision !== state.revision) {
          enforceTimeout();
          if (state.ownerToken) await refreshOwnerData(true);
        }
      } catch (err) {
        if (err instanceof StaleSession || !state.ownerToken) return;
        state.ownerHeartbeat = 0;
        await new Promise(resolve => setTimeout(resolve, 4000));
      }
    }
  }

  function lockOwner(fromUnauthorized) {
    state.ownerEpoch++;
    state.snapshotEpoch++;
    state.ownerRequests.abort(new StaleSession());
    state.ownerRequests = new AbortController();
    state.ownerToken = '';
    state.status = null;
    state.readiness = null;
    state.accounts = [];
    state.grants = [];
    state.profiles = [];
    builderSignature = null;
    state.hitch = null;
    state.pending = [];
    state.audit = [];
    state.lastCreatedGrant = null;
    ownerTokenInput.value = '';
    ownerTokenInput.type = 'password';
    toggleOwnerBtn.textContent = 'Show';
    finishConfirm(false);
    setConnectDialogError('');
    ui.closeSetup();
    for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
    for (const id of ['confirm-dialog-body', 'find-results', 'grant-builder-card', 'grants-list', 'pending-list', 'task-list', 'audit-list', 'connect-dialog-body', 'connect-ai-body', 'setup-body', 'agent-list', 'source-list']) byId(id).replaceChildren();
    byId('find-input').value = '';
    byId('account-filter').value = '';
    byId('account-count').textContent = '';
    clearClientSession(false);
    clearNotice();
    renderAll();
    if (fromUnauthorized) {
      showNotice('Owner session expired or invalid. Unlock again.', 'error');
    }
  }

  async function launchDemoGrant(kind) {
    if (!state.ownerToken || !state.status?.demo) return;
    const isWork = kind === 'work';
    const targets = state.accounts.filter(a => isWork
      ? ['demo-work-gmail', 'demo-outlook', 'demo-github', 'demo-gcalendar', 'demo-gdrive', 'demo-offline'].includes(a.id)
      : a.id === 'demo-personal-gmail');
    const targetIds = targets.map(a => a.id);
    if (!targetIds.length) throw new Error('No matching demo accounts found.');

    const label = isWork ? 'Work AI (demo)' : 'Personal AI (demo)';
    const perms = ['search', 'read', 'reply', 'comment'].filter(op => targets.some(a => a.capabilities.includes(op)));
    const created = await ownerCall('grant', { name: label, accounts: targetIds, permissions: perms, shortcut: kind });
    await refreshOwnerData();

    byId('token').value = created.token;
    setTab('inbox');
    await connectClientGrant(created.token);
    showNotice(
      isWork
        ? 'Loaded Work AI (demo) into Unified inbox. Personal Gmail remains isolated and hidden.'
        : 'Loaded Personal AI (demo) into Unified inbox. Only Personal Gmail is accessible.',
      'info'
    );
  }

  const accountFilter = byId('account-filter');
  accountFilter.addEventListener('input', renderDirectory);

  function renderDemoQuickStart(slotId) {
    const slot = byId(slotId);
    slot.replaceChildren();
    if (isPreview || !state.ownerToken || !state.status?.demo || state.demoBannerDismissed) return;

    const banner = el('div', undefined, 'demo-banner');
    const copy = el('div', undefined, 'demo-banner-copy');
    copy.append(
      el('h2', 'Try the inbox with sample accounts'),
      el('p', 'Compare what a work app and a personal app can see.')
    );
    const actions = el('div', undefined, 'demo-banner-actions');
    const workBtn = el('button', 'Work inbox', 'btn btn-secondary');
    workBtn.setAttribute('aria-label', 'Explore Work AI in Inbox');
    workBtn.type = 'button';
    workBtn.addEventListener('click', () => runWithNotice(async () => {
      const done = setBusy(workBtn, true, 'Loading…');
      try { await launchDemoGrant('work'); } finally { done(); }
    }));

    const personalBtn = el('button', 'Personal inbox', 'btn btn-secondary');
    personalBtn.setAttribute('aria-label', 'Explore Personal AI in Inbox');
    personalBtn.type = 'button';
    personalBtn.addEventListener('click', () => runWithNotice(async () => {
      const done = setBusy(personalBtn, true, 'Loading…');
      try { await launchDemoGrant('personal'); } finally { done(); }
    }));

    const dismissBtn = el('button', 'Dismiss', 'btn btn-ghost btn-sm');
    dismissBtn.type = 'button';
    dismissBtn.addEventListener('click', () => {
      state.demoBannerDismissed = true;
      renderDemoQuickStart('accounts-demo-slot');

    });

    actions.append(workBtn, personalBtn, dismissBtn);
    banner.append(copy, actions);
    slot.append(banner);
  }

  /* -------------------- Tab 1: Accounts Directory -------------------- */
  function renderAccounts() {
    byId('refresh-accounts').hidden = isPreview || !state.ownerToken;
    byId('connect-account').hidden = false;
    renderDemoQuickStart('accounts-demo-slot');
    byId('accounts-subtitle').textContent = isPreview
      ? 'These are examples. Any changes stay in this tab.'
      : 'New connections stay private until you share them with an app.';
    renderDirectory();
  }

  function renderDirectory() {
    const dir = byId('directory');
    dir.replaceChildren();
    const accounts = isPreview ? state.previewAccounts : state.accounts;
    byId('account-index').hidden = !accounts.length;
    if (!isPreview && !state.ownerToken) return;
    const grants = (isPreview ? state.previewGrants : state.grants).filter(g => !g.revoked && !g.expired);
    const query = accountFilter.value.trim().toLowerCase();
    const list = !query ? accounts : accounts.filter(a =>
      [a.label, a.identity, providerMeta(a.provider).name].some(v => v.toLowerCase().includes(query)));
    byId('account-count').textContent = (query ? list.length + ' of ' : '') + accounts.length
      + (accounts.length === 1 ? ' account' : ' accounts');
    if (accounts.length && !list.length) {
      const empty = el('div', undefined, 'empty-card');
      empty.append(el('h2', 'No matching accounts'), actionButton('Clear filter', () => {
        accountFilter.value = '';
        renderDirectory();
        accountFilter.focus();
      }));
      dir.append(empty);
      return;
    }

    if (!list.length) {
      const empty = el('div', undefined, 'empty-card');
      empty.append(
        el('h2', 'No accounts connected yet'),
        el('p', 'Choose a connector to see the sign-in steps and permissions. Accounts start with read-only access.')
      );
      const cta = el('button', 'Choose a provider', 'btn btn-primary');
      cta.type = 'button';
      cta.addEventListener('click', openConnectAccountDialog);
      empty.append(cta);
      dir.append(empty);
      return;
    }

    const order = [...Object.keys(PROVIDERS)];
    for (const acct of list) {
      if (!order.includes(acct.provider)) order.push(acct.provider);
    }

    for (const key of order) {
      const entries = list.filter(a => a.provider === key);
      if (!entries.length) continue;

      const meta = providerMeta(key);
      const card = el('section', undefined, 'provider-card');

      const head = el('div', undefined, 'provider-card-head');
      const title = el('div', undefined, 'provider-card-title');
      const iconBox = el('div', undefined, 'provider-icon-box');
      iconBox.append(makeIcon(meta.icon));
      title.append(iconBox, el('h2', meta.name));
      head.append(title);
      card.append(head);

      const ul = el('ul', undefined, 'accounts-list');
      for (const acct of entries) {
        const li = el('li', undefined, 'account-tile');
        li.dataset.accountId = acct.id;
        const who = el('div', undefined, 'account-who');
        who.append(el('strong', acct.label), el('span', acct.identity, 'muted'));
        const shared = el('div', undefined, 'account-shared');
        const apps = grants.filter(g => asList(g.accounts).includes(acct.id));
        if (apps.length) {
          shared.append(el('small', 'Shared with', 'field-hint'));
          const names = el('div', undefined, 'row-wrap');
          for (const app of apps) names.append(actionButton(app.name, () => revealEntry('access', 'grantId', app.id), 'inline-action'));
          shared.append(names);
        } else {
          shared.append(glyph('lock'), el('span', 'Private'));
        }
        const capabilities = el('div', undefined, 'account-capabilities');
        const caps = acct.capabilities || [];
        const descriptions = {search:'Search', read:'Read', reply:'Propose replies', comment:'Propose comments'};
        const reads = caps.filter(op => ['search', 'read'].includes(op));
        const proposals = caps.filter(op => ['reply', 'comment'].includes(op));
        capabilities.append(el('span', reads.map(op => descriptions[op]).join(', ') || 'Unavailable'));
        if (proposals.length) capabilities.append(el('small', proposals.map(op => descriptions[op]).join(', '), 'field-hint'));
        li.append(who, capabilities, shared);

        if (!isPreview) {
          const discBtn = el('button', 'Disconnect', 'btn btn-ghost btn-sm disconnect');
          discBtn.type = 'button';
          discBtn.addEventListener('click', () => runWithNotice(async () => {
            const ok = await askConfirm({
              title: 'Disconnect ' + acct.label + '?',
              bodyNodes: [
                el('p', acct.provider === 'webhook_inbox'
                  ? 'Disconnecting this inbox deletes every saved message, invalidates its signing key and updates or revokes affected AI grants.'
                  : 'Disconnecting ' + acct.identity + ' deletes its stored credentials and any pending write proposals, and updates or revokes affected AI grants.')
              ],
              confirmText: 'Confirm disconnect',
              danger: true
            });
            if (!ok) return;
            const done = setBusy(discBtn, true, 'Disconnecting…');
            try {
              await ownerCall('disconnect', { id: acct.id });
              if (state.clientAccounts.some(a => a.id === acct.id)) clearClientSession(false);
              await refreshOwnerData();
              showNotice('Disconnected ' + acct.label + '.', 'success');
            } finally {
              done();
            }
          }));
          if (acct.provider === 'webhook_inbox' && state.hitch?.configurable) {
            const actions = el('div', undefined, 'gmail-actions');
            actions.append(actionButton('View events', () => openEvents(ui,acct.id)), discBtn);
            li.append(actions);
          } else if (acct.can_reconnect && state.hitch?.enabled) {
            const actions = el('div', undefined, 'gmail-actions');
            const signIn = actionButton('Reconnect', async button => {
              const ok = await askConfirm({
                title: 'Reconnect ' + acct.label + '?',
                bodyNodes: [
                  el('p', 'Sign in to Google as ' + acct.identity + '. Hitch will replace the saved login only if Google verifies the same account.'),
                  el('p', 'Gmail stays read-only. Apps keep their current permissions and label restrictions.', 'alert-info')
                ],
                confirmText: 'Continue with Google'
              });
              if (!ok || !state.ownerToken) return;
              const done = setBusy(button, true, 'Connecting…');
              try {
                const response = await ownerCall('oauth_reconnect', {id:acct.id, confirm:true});
                if (state.accounts.some(a => a.id === acct.id && a.identity === acct.identity)) location.assign(response.url);
              } finally { done(); }
            });
            actions.append(signIn, discBtn);
            li.append(actions);
          } else li.append(discBtn);
        } else if (acct.custom) {
          const remBtn = el('button', 'Remove', 'btn btn-ghost btn-sm');
          remBtn.type = 'button';
          remBtn.addEventListener('click', () => {
            state.previewAccounts = state.previewAccounts.filter(x => x.id !== acct.id);
            renderAll();
          });
          li.append(remBtn);
        }

        ul.append(li);
      }
      card.append(ul);
      dir.append(card);
    }
  }

  /* -------------------- Connect Account Modal -------------------- */
  const connectDialog = byId('connect-dialog');

  function closeConnectDialog() {
    if (connectDialog.open) connectDialog.close();
  }

  byId('connect-dialog-close').addEventListener('click', closeConnectDialog);
  connectDialog.addEventListener('close', () => {
    if (connectDialog.open) return;
    byId('connect-dialog-body').replaceChildren();
    const statusBox = byId('connect-dialog-status');
    statusBox.replaceChildren();
    statusBox.hidden = true;
  });

  function setConnectDialogError(msg) {
    const box = byId('connect-dialog-status');
    box.replaceChildren();
    if (!msg) {
      box.hidden = true;
      return;
    }
    box.append(el('div', msg, 'alert-error'));
    box.hidden = false;
  }

  async function openConnectAccountDialog(initial = {}) {
    setConnectDialogError('');
    const body = byId('connect-dialog-body');
    body.replaceChildren();

    if (isPreview) {
      byId('connect-dialog-title').textContent = 'Add an example account';
      body.append(el('p', 'Try how another account fits into the directory. Example entries stay in page memory only.', 'muted'));

      const form = el('form', undefined, 'stack');
      const provField = el('label', undefined, 'field');
      provField.append(el('span', 'Provider'));
      const select = el('select');
      for (const [key, meta] of Object.entries(PROVIDERS)) {
        select.add(new Option(meta.name, key));
      }
      provField.append(select);

      const identField = el('label', undefined, 'field');
      identField.append(el('span', 'Email, handle, or workspace'));
      const identInput = el('input');
      identInput.type = 'text';
      identInput.required = true;
      identInput.placeholder = 'alex@studio.co';
      identField.append(identInput);

      const labelField = el('label', undefined, 'field');
      labelField.append(el('span', 'Account label'));
      const labelInput = el('input');
      labelInput.type = 'text';
      labelInput.required = true;
      labelInput.maxLength = 100;
      labelInput.placeholder = 'Work, Personal, Studio…';
      labelField.append(labelInput);

      const submitBtn = el('button', 'Add example account', 'btn btn-primary');
      submitBtn.type = 'submit';
      form.append(provField, identField, labelField, submitBtn);

      form.addEventListener('submit', event => {
        event.preventDefault();
        setConnectDialogError('');
        const identity = identInput.value.trim();
        const label = labelInput.value.trim();
        if (!identity || !label) {
          setConnectDialogError('Enter both an example identity and a label.');
          return;
        }
        if (state.previewAccounts.some(a => a.provider === select.value && a.identity === identity)) {
          setConnectDialogError('This example account is already in your directory.');
          return;
        }
        state.previewAccounts.push({
          id: 'preview-custom-' + Date.now(),
          provider: select.value,
          identity,
          label,
          mode: 'preview',
          capabilities: ['search', 'read'],
          custom: true
        });
        renderAll();
        closeConnectDialog();
      });

      body.append(form);
      connectDialog.showModal();
      select.focus();
      return;
    }

    if (!state.ownerToken) {
      setTab('accounts');
      requestAnimationFrame(() => ownerTokenInput.focus());
      showNotice('Unlock Hitch first to connect provider accounts.', 'info');
      return;
    }

    if (state.status?.demo) {
      byId('connect-dialog-title').textContent = 'Demo mode active';
      body.append(
        el('div', 'Live provider connections are disabled in --demo mode so synthetic fixtures stay completely separate from real databases.', 'alert-info'),
        el('p', 'Explore sample accounts here. Start Hitch in live mode with a separate database and key to connect real accounts.', 'muted')
      );

      const quickRow = el('div', undefined, 'row-wrap');
      const workBtn = el('button', 'Explore Work AI in Inbox', 'btn btn-primary');
      workBtn.type = 'button';
      workBtn.addEventListener('click', () => runWithNotice(async () => {
        closeConnectDialog();
        await launchDemoGrant('work');
      }));
      const accessBtn = el('button', 'Build custom grant in App access', 'btn btn-secondary');
      accessBtn.type = 'button';
      accessBtn.addEventListener('click', () => {
        closeConnectDialog();
        setTab('access');
      });
      quickRow.append(workBtn, accessBtn);

      const snip = el('div', undefined, 'snippet-box');
      const head = el('div', undefined, 'snippet-head');
      head.append(el('span', 'Start Hitch in live mode', 'snippet-title'));
      const cmdPre = el('pre');
      cmdPre.textContent = 'hitch --db live.sqlite --key live.key';
      const copyCmdBtn = el('button', undefined, 'btn btn-secondary btn-sm');
      copyCmdBtn.type = 'button';
      const copyCap = el('span', 'Copy');
      copyCmdBtn.append(makeIcon('/ui/assets/copy.svg'), copyCap);
      copyCmdBtn.addEventListener('click', () => copyText(cmdPre.textContent, copyCap, cmdPre));
      head.append(copyCmdBtn);
      snip.append(head, cmdPre);

      body.append(quickRow, snip);
      connectDialog.showModal();
      return;
    }

    byId('connect-dialog-title').textContent = 'Add account';
    const loading = el('p', 'Checking provider OAuth configuration…', 'muted');
    body.append(loading);
    connectDialog.showModal();

    try {
      const readiness = await ownerCall('readiness', {});
      if (!connectDialog.open || !loading.isConnected) return;
      state.readiness = readiness;
      renderLiveConnectDialog(readiness, initial);
    } catch (err) {
      if (!connectDialog.open || !loading.isConnected) return;
      body.replaceChildren();
      setConnectDialogError(err.message || 'Unable to load provider readiness.');
    }
  }

  function renderLiveConnectDialog(readiness, initial) {
    const body = byId('connect-dialog-body');
    body.replaceChildren();
    setConnectDialogError('');

    const providersList = readiness.providers || [];
    const preset = providersList.find(p => p.id === initial.provider);
    if (initial.provider && !preset) {
      setConnectDialogError('This connector is unavailable in the current installation.');
      return;
    }
    if (preset) state.selectedReadinessProvider = preset.id;
    if (!providersList.some(p => p.id === state.selectedReadinessProvider)) {
      state.selectedReadinessProvider = providersList[0]?.id || 'gmail';
    }

    const pickerGrid = el('div', undefined, 'readiness-grid');
    const detailMount = el('div', undefined, 'stack');

    function drawSelected() {
      for (const btn of pickerGrid.querySelectorAll('.readiness-option')) {
        btn.setAttribute('aria-pressed', btn.dataset.provider === state.selectedReadinessProvider ? 'true' : 'false');
      }
      detailMount.replaceChildren();
      setConnectDialogError('');

      const p = providersList.find(x => x.id === state.selectedReadinessProvider) || providersList[0];
      if (!p) return;
      if (p.source_account) {
        detailMount.append(sourceAccountForm(p, {ownerCall, askConfirm, refreshOwnerData, closeConnectDialog, showNotice}, p === preset ? initial : {}));
        return;
      }
      const meta = providerMeta(p.id);

      const statusBanner = el('div', undefined, p.configured ? 'alert-success' : 'alert-warning');
      if (p.manual_only) {
        statusBanner.className = 'alert-info';
        statusBanner.textContent = 'This connector uses a provider token. You will need to reconnect when it expires.';
      } else if (p.configured) {
        statusBanner.textContent = p.name + ' OAuth is configured and ready.';
      } else {
        statusBanner.textContent = 'Set ' + p.env_vars.join(' and ') + ' before starting Hitch to enable ' + p.name + ' OAuth.';
      }
      detailMount.append(statusBanner);

      if (p.guide) detailMount.append(el('p', p.guide, 'field-hint'));
      let envBox;
      if (!p.manual_only && !p.configured) {
        envBox = el('div', undefined, 'snippet-box');
        const envHead = el('div', undefined, 'snippet-head');
        envHead.append(el('span', 'Required environment variables', 'snippet-title'));
        const envPre = el('pre');
        envPre.textContent = p.env_vars.map(v => v + '=your_value').join('\n');
        const copyEnvBtn = el('button', undefined, 'btn btn-secondary btn-sm');
        copyEnvBtn.type = 'button';
        const envCap = el('span', 'Copy');
        copyEnvBtn.append(makeIcon('/ui/assets/copy.svg'), envCap);
        copyEnvBtn.addEventListener('click', () => copyText(envPre.textContent, envCap, envPre));
        envHead.append(copyEnvBtn);
        envBox.append(envHead, envPre);
        detailMount.append(envBox);
      }

      const cbBox = el('div', undefined, 'snippet-box');
      const cbHead = el('div', undefined, 'snippet-head');
      cbHead.append(el('span', 'OAuth redirect / callback URL', 'snippet-title'));
      const cbPre = el('pre');
      cbPre.textContent = p.callback_url;
      const copyCbBtn = el('button', undefined, 'btn btn-secondary btn-sm');
      copyCbBtn.type = 'button';
      const cbCap = el('span', 'Copy');
      copyCbBtn.append(makeIcon('/ui/assets/copy.svg'), cbCap);
      copyCbBtn.addEventListener('click', () => copyText(p.callback_url, cbCap, cbPre));
      cbHead.append(copyCbBtn);
      cbBox.append(cbHead, cbPre);
      if (p.prefix === 'GOOGLE') {
        cbBox.append(el('span', 'Google MCP mode · ' + (readiness.google_mcp_mode || 'default'), 'field-hint'));
      }
      const scopes = el('span', undefined, 'field-hint');
      if (!p.manual_only) {
        scopes.setAttribute('aria-live', 'polite');
        cbBox.append(scopes);
        detailMount.append(cbBox);
      }

      const oauthForm = el('form', undefined, 'stack');
      const labelField = el('label', undefined, 'field');
      labelField.append(el('span', 'Account label'));
      const labelInput = el('input');
      labelInput.type = 'text';
      labelInput.required = true;
      labelInput.maxLength = 100;
      labelInput.placeholder = 'Work ' + p.name + ' or Personal ' + p.name;
      labelField.append(labelInput);

      const writeDisabled = !readiness.live_writes || !p.supports_write;
      const writeLabel = el('label', undefined, 'check-tile' + (writeDisabled ? ' is-disabled' : ''));
      const writeCheck = el('input');
      writeCheck.type = 'checkbox';
      writeCheck.disabled = writeDisabled;
      function updateRequestedScopes() {
        if (p.manual_only) return;
        const requested = [...p.read_scopes];
        if (!writeCheck.disabled && writeCheck.checked && p.write_scope) requested.push(p.write_scope);
        scopes.textContent = 'Requested permissions · ' + requested.join(', ');
      }
      writeCheck.addEventListener('change', updateRequestedScopes);
      updateRequestedScopes();
      const writeText = el('span', undefined, 'check-tile-text');
      writeText.append(el('strong', 'Enable write proposals (reply / comment)'));
      writeText.append(
        el(
          'small',
          !p.supports_write
            ? p.name + ' adapter supports search and read only.'
            : !readiness.live_writes
              ? 'Start Hitch with --enable-live-writes to allow owner-approved proposals.'
              : 'Even with this enabled, every reply or comment requires manual approval.'
        )
      );
      writeLabel.append(writeCheck, writeText);

      const oauthBtn = el('button', 'Continue with ' + meta.name, 'btn btn-primary');
      oauthBtn.type = 'submit';
      oauthBtn.disabled = !p.configured;
      let application;
      if (!p.manual_only && Array.isArray(readiness.oauth_apps)) {
        const chooser = chooseApplication(p, readiness, {ownerCall, askConfirm, onChange(id, ready) {
          application = id || undefined;
          oauthBtn.disabled = !ready;
          statusBanner.className = ready ? 'alert-success' : 'alert-info';
          statusBanner.textContent = ready ? p.name + ' sign-in is ready.'
            : 'Add a sign-in application below, or set the two environment variables before starting Hitch.';
          if (envBox) envBox.hidden = ready;
          const badge = pickerGrid.querySelector('[aria-pressed="true"] .pill');
          if (badge && !(p.id === 'github' && readiness.github_cli)) {
            badge.textContent = ready ? 'OAuth Ready' : 'Set up sign-in';
            badge.className = 'pill ' + (ready ? 'pill-ok' : 'pill-warn');
          }
        }});
        detailMount.insertBefore(chooser, envBox || cbBox);
      }
      oauthForm.append(labelField, writeLabel, oauthBtn);
      if (p.manual_only) {
        writeLabel.hidden = true;
        oauthBtn.hidden = true;
      }

      oauthForm.addEventListener('submit', async event => {
        event.preventDefault();
        setConnectDialogError('');
        const label = labelInput.value.trim();
        if (!label) {
          setConnectDialogError('Enter an account label.');
          return;
        }
        const done = setBusy(oauthBtn, true, 'Starting OAuth…');
        try {
          const res = await ownerCall('oauth_start', { provider: p.id, label, app: application, write: !writeCheck.disabled && writeCheck.checked });
          if (connectDialog.open && oauthForm.isConnected) location.assign(res.url);
        } catch (err) {
          if (oauthForm.isConnected) setConnectDialogError(err.message || 'Could not start provider OAuth.');
          done();
        }
      });

      detailMount.append(oauthForm);

      if (p.id === 'github' && readiness.github_cli) {
        const cli = el('form', undefined, 'stack');
        const repo = el('label', undefined, 'field');
        const name = el('input');
        name.placeholder = 'owner/repository';
        name.required = true;
        name.maxLength = 201;
        name.autocomplete = 'off';
        repo.append(el('span', 'GitHub repository'), name);
        const connect = el('button', 'Connect with GitHub CLI', 'btn btn-primary');
        connect.type = 'submit';
        cli.append(el('strong', 'Use your GitHub CLI login'),
          el('p', 'Read issues and pull requests in one repository. Hitch checks the active identity on each request. Comments stay off.', 'field-hint'),
          repo, connect);
        cli.addEventListener('submit', async event => {
          event.preventDefault();
          setConnectDialogError('');
          const repository = name.value.trim();
          const label = labelInput.value.trim() || repository;
          const done = setBusy(connect, true, 'Checking GitHub…');
          try {
            await ownerCall('connect_repository', {repository, label, confirm: true});
            await refreshOwnerData();
            if (cli.isConnected) closeConnectDialog();
            showNotice('Connected ' + repository + ' for reading.', 'success');
          } catch (err) {
            if (cli.isConnected) setConnectDialogError(err.message || 'Check your GitHub CLI sign-in.');
          } finally {
            done();
          }
        });
        // The label is shared across all methods. Keep OAuth setup out of
        // the path of a local reader who already has GitHub CLI installed.
        const alternatives = el('details', undefined, 'accordion-details');
        const oauthOptions = el('div', undefined, 'stack');
        alternatives.append(el('summary', 'Connect using GitHub OAuth instead'), oauthOptions);
        oauthOptions.append(...Array.from(detailMount.children));
        detailMount.append(labelField, cli);
        if (!writeDisabled) detailMount.append(writeLabel);
        detailMount.append(alternatives);
      }

      const manualDetails = el('details', undefined, 'accordion-details');
      manualDetails.append(el('summary', p.manual_only ? 'Connect with a provider token' : 'Advanced · Connect manually with a provider token'));
      manualDetails.open = Boolean(p.manual_only);
      const manualForm = el('form', undefined, 'stack');
      manualForm.append(
        el('p', 'Use a token limited to the account and data you intend to share. Hitch encrypts it on the server.', 'field-hint')
      );
      const tokenField = el('label', undefined, 'field');
      tokenField.append(el('span', p.name + ' access token'));
      const tokenInput = el('input');
      tokenInput.type = 'password';
      tokenInput.autocomplete = 'off';
      tokenInput.required = true;
      tokenInput.placeholder = 'Paste provider token…';
      tokenField.append(tokenInput);
      const manualBtn = el('button', 'Verify and connect', 'btn btn-secondary');
      manualBtn.type = 'submit';
      manualForm.append(tokenField, manualBtn);

      manualForm.addEventListener('submit', async event => {
        event.preventDefault();
        setConnectDialogError('');
        const label = labelInput.value.trim();
        const tok = tokenInput.value.trim();
        if (!label) {
          setConnectDialogError('Enter an account label above first.');
          labelInput.focus();
          return;
        }
        if (!tok) {
          setConnectDialogError('Enter a provider access token.');
          tokenInput.focus();
          return;
        }
        const done = setBusy(manualBtn, true, 'Verifying…');
        try {
          tokenInput.value = '';
          await ownerCall('connect', { provider: p.id, label, token: tok, write: !writeCheck.disabled && writeCheck.checked });
          await refreshOwnerData();
          if (manualForm.isConnected) closeConnectDialog();
          showNotice('Connected ' + label + ' (' + p.name + ').', 'success');
        } catch (err) {
          if (manualForm.isConnected) setConnectDialogError(err.message || 'Verification failed.');
        } finally {
          done();
        }
      });

      manualDetails.append(manualForm);
      detailMount.append(manualDetails);
    }

    for (const p of providersList) {
      const meta = providerMeta(p.id);
      const btn = el('button', undefined, 'readiness-option');
      btn.type = 'button';
      btn.dataset.provider = p.id;
      const top = el('span', undefined, 'readiness-option-top');
      top.append(makeIcon(meta.icon), el('span', p.name || meta.name));
      const badge = el('span', p.auth_label || (p.manual_only ? 'Provider token' : p.configured || readiness.oauth_apps?.some(a => a.family === p.prefix) ? 'OAuth Ready' : 'Set up sign-in'), 'pill ' + (p.manual_only ? 'pill-navy' : p.configured ? 'pill-ok' : 'pill-warn'));
      if (p.id === 'github' && readiness.github_cli) {
        badge.textContent = 'CLI detected';
        badge.className = 'pill pill-ok';
      }
      btn.append(top, badge);
      btn.addEventListener('click', () => {
        state.selectedReadinessProvider = p.id;
        drawSelected();
      });
      pickerGrid.append(btn);
    }

    const filter = el('input');
    filter.type = 'search';
    filter.placeholder = 'Find a connector';
    filter.setAttribute('aria-label', 'Find a connector');
    const category = el('select');
    category.setAttribute('aria-label', 'Connector category');
    const categories = {
      'All connectors': providersList.map(p => p.id),
      'Mail and calendar': ['gmail', 'outlook', 'gcalendar'],
      'Files and knowledge': ['gdrive', 'onedrive', 'notion'],
      'Conversations': ['teams', 'slack'],
      'Development': ['github', 'gitlab', 'linear'],
      'Business': ['stripe'],
      'Custom MCP': providersList.filter(p => p.upstream).map(p => p.id),
      'Connected': state.accounts.map(a => a.provider)
    };
    for (const p of providersList) {
      if (p.category) (categories[p.category] ??= []).push(p.id);
    }
    for (const [title, ids] of Object.entries(categories)) {
      if (providersList.some(p => ids.includes(p.id))) category.add(new Option(title, title));
    }
    function filterProviders() {
      const ids = categories[category.value];
      const needle = filter.value.toLowerCase().trim();
      for (const option of pickerGrid.children) {
        option.hidden = !ids.includes(option.dataset.provider) || !option.textContent.toLowerCase().includes(needle);
      }
      const first = pickerGrid.querySelector('button:not([hidden])');
      detailMount.hidden = !first;
      if (first && !pickerGrid.querySelector('button:not([hidden])[aria-pressed="true"]')) first.click();
      setConnectDialogError(first ? '' : 'No match. Try another category or search term.');
    }
    category.addEventListener('change', filterProviders);
    filter.addEventListener('input', filterProviders);
    body.append(el('p', 'Choose a connector and review its permissions. Share the account with each app separately.', 'field-hint'),
      category, filter, pickerGrid, detailMount);
    drawSelected();
    if (preset) {
      filter.value = preset.name;
      filterProviders();
      const label = detailMount.querySelector('[aria-label="Account label"]') || detailMount.querySelector('form label.field > input[type="text"][maxlength="100"]');
      if (label && initial.label) label.value = String(initial.label).slice(0, 100);
      const app = readiness.oauth_apps?.find(a => a.family === preset.prefix && a.label === initial.applicationLabel);
      const choice = detailMount.querySelector('.oauth-apps select');
      if (choice && app) {
        choice.value = app.id;
        choice.dispatchEvent(new Event('change'));
      } else if (initial.applicationLabel && !app) {
        setConnectDialogError('The saved sign-in application is unavailable. Choose or add the matching application before continuing.');
      }
    }
  }

  byId('connect-account').addEventListener('click', openConnectAccountDialog);
  byId('refresh-accounts').addEventListener('click', () => runWithNotice(async () => {
    const btn = byId('refresh-accounts');
    const done = setBusy(btn, true, 'Refreshing…');
    try { await refreshOwnerData(); } finally { done(); }
  }));

  /* -------------------- Connect an AI Modal -------------------- */
  const connectAiDialog = byId('connect-ai-dialog');

  function getAiSnippets() {
    return {
      claude: {
        name: 'Claude Code',
        icon: '/ui/assets/claude.svg',
        code: 'claude mcp add --transport http hitch ' + endpointUrl,
        note: 'Run this command, then open /mcp inside Claude Code, pick Hitch, and approve the access to share.'
      },
      codex: {
        name: 'Codex CLI',
        icon: '/ui/assets/codex.svg',
        code: 'codex mcp add hitch --url ' + endpointUrl + '\ncodex mcp login hitch --oauth-client-registration dcr',
        note: 'For manual setup, run these commands in a terminal. Skip the first if Hitch is already configured.'
      },
      cursor: {
        name: 'Cursor',
        icon: '/ui/assets/cursor.svg',
        code: JSON.stringify({ mcpServers: { hitch: { url: endpointUrl } } }, null, 2),
        note: 'Add this entry to .cursor/mcp.json (or global MCP config) and click Connect in Cursor settings.'
      },
      antigravity: {
        name: 'Antigravity',
        icon: '/ui/assets/antigravity.svg',
        code: JSON.stringify({ mcpServers: { hitch: { serverUrl: endpointUrl } } }, null, 2),
        note: 'Add to ~/.gemini/config/mcp_config.json (or Manage MCP Servers -> View raw config) and sign in via browser consent.'
      },
      devin: {
        name: 'Devin CLI',
        icon: '/ui/assets/devin.svg',
        code: 'devin mcp add -s user hitch ' + endpointUrl + '\ndevin mcp login hitch',
        note: 'Use a current Devin CLI. The first command adds Hitch for your user. Skip it if already configured. Review the browser consent before sharing.'
      },
      ...clientSnippets(endpointUrl),
      generic: {
        name: 'Generic OAuth / HTTP',
        icon: '/ui/assets/brand.svg',
        code: [
          'MCP Endpoint: ' + endpointUrl,
          'Auth Server Metadata: ' + location.origin + '/.well-known/oauth-authorization-server',
          'Resource Metadata: ' + location.origin + '/.well-known/oauth-protected-resource/mcp',
          'Scope: mcp | PKCE: S256 | RFC 8707 resource: ' + endpointUrl
        ].join('\n'),
        note: 'Supports Dynamic Client Registration (/register) and HTTPS Client ID Metadata Documents (CIMD).'
      }
    };
  }

  function renderConnectAiDialog() {
    const body = byId('connect-ai-body');
    body.replaceChildren();

    const snippets = getAiSnippets();
    const epBox = el('div', undefined, 'row-between client-endpoint');
    const epPre = el('code');
    epPre.textContent = endpointUrl;
    const epCopyBtn = el('button', undefined, 'btn btn-secondary btn-sm');
    epCopyBtn.type = 'button';
    const epCap = el('span', 'Copy endpoint');
    epCopyBtn.append(makeIcon('/ui/assets/copy.svg'), epCap);
    epCopyBtn.addEventListener('click', () => copyText(endpointUrl, epCap, epPre));
    epBox.append(epPre, epCopyBtn);
    body.append(
      el('p', 'Add Hitch once. Choose what the app can use when you sign in.', 'muted'),
      epBox
    );

    const picker = el('div', undefined, 'app-picker');
    const snippetSlot = el('div', undefined, 'stack');
    let clients = [];

    function drawClient() {
      for (const btn of picker.querySelectorAll('button')) {
        btn.setAttribute('aria-pressed', btn.dataset.client === state.activeAiTab ? 'true' : 'false');
        btn.className = 'btn btn-sm ' + (btn.dataset.client === state.activeAiTab ? 'btn-primary' : 'btn-secondary');
        const app = clients.find(c => c.id === btn.dataset.client);
        if (app) {
          const hint = clientHint(app);
          btn.querySelector('small').textContent = hint;
          btn.setAttribute('aria-description', hint);
        }
      }
      snippetSlot.replaceChildren();
      const s = {...(snippets[state.activeAiTab] || snippets.claude)};
      const client = clients.find(c => c.id === state.activeAiTab);
      if (client?.detected || client?.automatic) {
        snippetSlot.append(clientSetup(client, s, {
          endpoint:endpointUrl, ownerCall, askConfirm,
          close:() => connectAiDialog.close(),
          redraw(focus = false) {
            if (!connectAiDialog.open || !snippetSlot.isConnected || client.id !== state.activeAiTab) return;
            drawClient();
            if (focus) snippetSlot.querySelector('[role=status]')?.focus();
          }
        }));
      }
      const box = el('div', undefined, 'snippet-box');
      const head = el('div', undefined, 'snippet-head');
      const title = el('span', undefined, 'snippet-title');
      title.append(makeIcon(s.icon), el('span', (client?.detected || client?.automatic) && !client.receipt ? 'Manual setup' : s.name));
      const copyBtn = el('button', undefined, 'btn btn-secondary btn-sm');
      copyBtn.type = 'button';
      const cap = el('span', 'Copy');
      copyBtn.append(makeIcon('/ui/assets/copy.svg'), cap);
      const pre = el('pre');
      pre.textContent = s.code;
      copyBtn.addEventListener('click', () => copyText(s.code, cap, pre));
      head.append(title);
      box.append(head);
      if (s.code) {
        head.append(copyBtn);
        box.append(pre);
      }
      box.append(el('p', s.note, 'field-hint'));
      snippetSlot.append(box);
    }

    for (const [key, s] of Object.entries(snippets)) {
      const btn = el('button', undefined, 'btn btn-sm btn-secondary');
      btn.type = 'button';
      btn.dataset.client = key;
      const label = el('span', s.name);
      const hint = el('small', key === 'generic' ? 'Other apps' : '');
      hint.setAttribute('aria-hidden', 'true');
      label.append(hint);
      btn.append(makeIcon(s.icon), label);
      btn.addEventListener('click', () => {
        state.activeAiTab = key;
        drawClient();
      });
      picker.append(btn);
    }

    clientPicker(picker);
    body.append(picker, snippetSlot);
    if (state.hitch?.configurable && !isPreview) {
      body.append(actionButton('Import from another app', () => {
        connectAiDialog.close();
        openClientImport(ui);
      }));
    }
    drawClient();
    connectAiDialog.showModal();
    if (state.ownerToken && location.hostname === '127.0.0.1') {
      ownerCall('clients').then(data => {
        if (!connectAiDialog.open || !body.contains(picker)) return;
        clients = data;
        drawClient();
      }).catch(() => {});
    }
  }

  byId('open-connect-ai').addEventListener('click', renderConnectAiDialog);
  byId('access-connect-ai').addEventListener('click', () => {
    const builder = byId('grant-builder-card');
    if (isPreview || !state.ownerToken) return;
    byId('grant-name-input')?.focus({preventScroll: true});
    builder.scrollIntoView({ block: 'start' });
  });
  byId('connect-ai-close').addEventListener('click', () => connectAiDialog.close());

  /* -------------------- Tab 2: App access (Switchboard & Grants) -------------------- */
  function renderTokenReveal() {
    const slot = byId('token-reveal-slot');
    slot.replaceChildren();
    if (!state.lastCreatedGrant || !state.ownerToken) return;
    const activeGrant = state.grants.find(x => x.id === state.lastCreatedGrant.id);
    if (!activeGrant || activeGrant.revoked) {
      state.lastCreatedGrant = null;
      return;
    }

    const g = state.lastCreatedGrant;
    const card = el('section', undefined, 'token-reveal');
    card.setAttribute('aria-label', 'New grant token');

    const topMeta = el('div', undefined, 'token-reveal-top');
    topMeta.append(el('span', 'Shown once', 'pill pill-cobalt'));
    const dismiss = el('button', 'Dismiss', 'btn btn-ghost btn-sm');
    dismiss.type = 'button';
    dismiss.addEventListener('click', () => {
      state.lastCreatedGrant = null;
      renderTokenReveal();
    });
    topMeta.append(dismiss);

    const code = el('code', g.token, 'token-reveal-code');

    const actions = el('div', undefined, 'row-wrap');
    const copyBtn = el('button', undefined, 'btn btn-secondary');
    copyBtn.type = 'button';
    const copyCap = el('span', 'Copy grant');
    copyBtn.append(makeIcon('/ui/assets/copy.svg'), copyCap);
    copyBtn.addEventListener('click', () => copyText(g.token, copyCap, code));

    const loadBtn = el('button', 'Load in Unified inbox', 'btn btn-primary');
    loadBtn.type = 'button';
    loadBtn.addEventListener('click', () => runWithNotice(async () => {
      byId('token').value = g.token;
      setTab('inbox');
      await connectClientGrant(g.token);
      showNotice('Loaded grant "' + g.name + '" into Unified inbox.', 'success');
    }));

    actions.append(copyBtn);
    if (g.accounts.length) actions.append(loadBtn);
    card.append(
      topMeta,
      el('h2', 'Grant created for ' + g.name),
      el('p', 'Copy this token now. Give it only to this app. Hitch keeps a one-way hash.', 'muted'),
      code,
      actions
    );
    slot.append(card);
  }

  function renderAccess() {
    renderTokenReveal();

    const workspace = byId('access-workspace');
    byId('access-connect-ai').hidden = isPreview || !state.ownerToken;
    if (!isPreview && !state.ownerToken) {
      workspace.hidden = true;
      return;
    }
    workspace.hidden = false;

    const grants = isPreview ? state.previewGrants : state.grants;
    const accts = isPreview ? state.previewAccounts : state.accounts;

    byId('grants-count').textContent = grants.length + (grants.length === 1 ? ' grant' : ' grants');
    const listEl = byId('grants-list');
    listEl.replaceChildren();

    if (!grants.length) {
      const empty = el('div', undefined, 'empty-card');
      empty.append(
        el('h3', 'No apps connected'),
        el('p', 'Choose Connect app to sign in through your app, or create a grant here for local use.')
      );
      listEl.append(empty);
    }

    for (const g of grants) {
      const acctIds = asList(g.accounts);
      const perms = asList(g.permissions);
      const access = asObject(g.access);
      const revoked = Boolean(g.revoked || g.expired);
      const hasWrite = perms.some(p => p === 'reply' || p === 'comment');

      const card = el('article', undefined, 'grant-card' + (revoked ? ' is-revoked' : ''));
      card.dataset.grantId = g.id;
      const head = el('div', undefined, 'grant-card-head');

      const titleGroup = el('div', undefined, 'grant-title-group');
      const titleRow = el('div', undefined, 'row-wrap');
      titleRow.append(
        el('h3', g.name),
        el('span', g.revoked ? 'Revoked' : g.expired ? 'Expired' : 'Active', 'pill ' + (revoked ? 'pill-danger' : 'pill-ok'))
      );
      if (hasWrite) titleRow.append(el('span', 'Write proposals', 'pill pill-warn'));
      titleGroup.append(titleRow);
      if (g.ends_at) titleGroup.append(el('small', (g.expired ? 'Expired ' : 'Expires ') + new Date(g.ends_at * 1000).toLocaleString(), 'field-hint'));
      head.append(titleGroup);

      if (!revoked) {
        const revBtn = el('button', 'Revoke', 'btn btn-danger-outline btn-sm');
        revBtn.type = 'button';
        revBtn.addEventListener('click', () => runWithNotice(async () => {
          if (isPreview) {
            g.revoked = 1;
            renderAll();
            showNotice('Preview grant "' + g.name + '" marked revoked.', 'info');
            return;
          }
          const ok = await askConfirm({
            title: 'Revoke ' + g.name + '?',
            bodyNodes: [
              el('p', 'Any MCP tokens and pending proposals created by "' + g.name + '" stop working immediately.')
            ],
            confirmText: 'Confirm revoke',
            danger: true
          });
          if (!ok) return;
          const done = setBusy(revBtn, true, 'Revoking…');
          try {
            await ownerCall('revoke', { id: g.id });
            if (state.clientId === g.id) clearClientSession(false);
            if (state.lastCreatedGrant?.id === g.id) {
              state.lastCreatedGrant = null;
              renderTokenReveal();
            }
            state.pending = state.pending.filter(p => p.grant_id !== g.id);
            renderApprovals();
            renderTopbar();
            await refreshOwnerData();
            showNotice('Revoked access for "' + g.name + '".', 'success');
          } finally {
            done();
          }
        }));
        head.append(revBtn);
      } else if (isPreview) {
        const restoreBtn = el('button', 'Restore preview', 'btn btn-secondary btn-sm');
        restoreBtn.type = 'button';
        restoreBtn.addEventListener('click', () => {
          g.revoked = 0;
          renderAll();
        });
        head.append(restoreBtn);
      }

      const chips = el('div', undefined, 'grant-chips');
      if (!acctIds.length) {
        chips.append(el('span', 'No accounts shared', 'field-hint'));
      } else {
        for (const id of acctIds) {
          const matched = accts.find(a => a.id === id);
          const chip = el('span', undefined, 'account-chip');
          if (matched) {
            chip.append(makeIcon(providerMeta(matched.provider).icon), el('span', matched.label + ' (' + matched.identity + ')'));
            const restricted = asObject(g.restrictions)[id];
            if (restricted) chip.append(el('small', 'Only ' + restricted.join(', ')));
          } else {
            chip.append(el('span', id));
          }
          chips.append(chip);
        }
      }

      const opsRow = el('div', undefined, 'grant-ops-row');
      const opsChips = el('div', undefined, 'cap-list');
      for (const op of perms) {
        const isWrite = op === 'reply' || op === 'comment';
        opsChips.append(el('span', op, 'cap-chip' + (isWrite ? ' cap-chip-write' : '')));
      }
      opsRow.append(opsChips);

      card.append(head, chips);
      if (perms.length) card.append(opsRow);
      if (state.hitch?.enabled && (state.hitch.agents.length || state.hitch.tools.length)) {
        card.append(sharingSummary(state.hitch, access));
        if (!revoked && !isPreview) card.append(actionButton('Edit access', () => editAccess(ui, g)));
      }
      listEl.append(card);
    }

    // Another device may change grants or profiles while the owner is typing.
    // Refresh the chooser independently. Never apply a new profile by name.
    const signature = JSON.stringify([accts, state.status, state.hitch?.agents, state.hitch?.tools]);
    if (!byId('grant-builder-card').childElementCount || builderSignature !== signature) {
      renderGrantBuilder(accts);
      builderSignature = signature;
    }
    refreshProfileOptions();
  }

  let builderSignature = null;

  function refreshProfileOptions(selected) {
    const picker = byId('profile-select');
    if (!picker) return;
    const current = selected ?? picker.value;
    const names = state.profiles.map(profile => profile.name);
    if (picker.length !== names.length + 1 || names.some((name, i) => name !== picker.options[i + 1].value)) {
      picker.replaceChildren(new Option('Apply a saved profile…', ''), ...names.map(name => new Option(name, name)));
    }
    picker.value = names.includes(current) ? current : '';
    byId('remove-profile').disabled = !picker.value;
  }

  function renderGrantBuilder(accts) {
    const builder = byId('grant-builder-card');
    builder.replaceChildren();

    if (isPreview) {
      builder.append(
        el('h2', 'Create grant preview'),
        el('p', 'Changes here stay in this tab. In Hitch you can also issue a local grant or approve a request from an app.', 'muted')
      );
      const demoBtn = el('button', 'Reset sample grants', 'btn btn-secondary');
      demoBtn.type = 'button';
      demoBtn.addEventListener('click', () => {
        state.previewGrants = INITIAL_PREVIEW_GRANTS.map(g => ({ ...g, accounts: [...g.accounts], permissions: [...g.permissions] }));
        renderAll();
      });
      builder.append(demoBtn);
      return;
    }

    builder.append(
      el('h2', 'Create local grant'),
      el('p', 'Use a token for a local app, script or the inbox. For OAuth sign-in choose Connect app.', 'muted')
    );

    const form = el('form', undefined, 'stack');
    const nameField = el('label', undefined, 'field');
    nameField.append(el('span', 'Client name'));
    const nameInput = el('input');
    nameInput.id = 'grant-name-input';
    nameInput.type = 'text';
    nameInput.required = true;
    nameInput.maxLength = 100;
    nameInput.placeholder = 'e.g. Work inbox, Research agent…';
    nameField.append(nameInput);

    const editor = sharingEditor(state.hitch);
    const scopeWrap = el('div', undefined, 'scope-group-list');
    const limitInputs = new Map();
    scopeWrap.append(el('span', 'Accounts to share', 'field'));

    if (!accts.length) {
      if (editor.panel.hidden) scopeWrap.append(el('p', 'Connect an account, agent or tool first.', 'muted'));
      else scopeWrap.hidden = true;
    } else {
      const grouped = new Map();
      for (const a of accts) {
        if (!grouped.has(a.provider)) grouped.set(a.provider, []);
        grouped.get(a.provider).push(a);
      }
      const order = [...Object.keys(PROVIDERS)];
      for (const a of accts) {
        if (!order.includes(a.provider)) order.push(a.provider);
      }
      for (const prov of order) {
        const items = grouped.get(prov);
        if (!items || !items.length) continue;
        const meta = providerMeta(prov);
        const box = el('div', undefined, 'scope-provider-box');
        const head = el('div', undefined, 'scope-provider-title');
        head.append(makeIcon(meta.icon), el('span', meta.name));
        box.append(head);
        for (const a of items) {
          const label = el('label', undefined, 'check-tile');
          const cb = el('input');
          cb.type = 'checkbox';
          cb.name = 'grant-account';
          cb.value = a.id;
          cb.disabled = Boolean(state.status?.team && !state.status.team.providers.includes(a.provider));
          const text = el('span', undefined, 'check-tile-text');
          text.append(el('strong', a.label), el('small', a.identity + ' · ' + a.mode));
          if (a.provider === 'tool_mapping') text.append(el('small','Also choose Allow for each mapped tool below. This app can then call that tool directly.'));
          label.append(cb, text);
          box.append(label);
          const rule = state.status?.limits?.[a.provider];
          if (rule) {
            const field = el('label', rule[0] + ' · optional', 'field consent-limit');
            const input = el('input');
            input.type = 'text';
            input.placeholder = rule[1];
            input.setAttribute('aria-label', rule[0] + ' for ' + a.label);
            field.append(input);
            field.hidden = true;
            cb.addEventListener('change', () => { field.hidden = !cb.checked; });
            limitInputs.set(a.id, input);
            box.append(field);
          }
        }
        scopeWrap.append(box);
      }
    }

    const opsWrap = el('div', undefined, 'stack');
    opsWrap.append(el('span', 'Allowed operations', 'field'),
      el('small', 'Applies only to selected accounts.', 'field-hint'));
    const writeBlocked = state.status && !state.status.live_writes && !state.status.demo;
    const opsMeta = [
      { id: 'search', title: 'search', sub: 'Search across selected accounts', defaultChecked: true, disabled: false },
      { id: 'read', title: 'read', sub: 'Open full item contents', defaultChecked: true, disabled: false },
      { id: 'reply', title: 'reply', sub: writeBlocked ? 'Disabled in read-only mode' : 'Propose email replies (requires approval)', defaultChecked: false, disabled: writeBlocked },
      { id: 'comment', title: 'comment', sub: writeBlocked ? 'Disabled in read-only mode' : 'Propose GitHub comments (requires approval)', defaultChecked: false, disabled: writeBlocked }
    ];
    for (const op of opsMeta) {
      const label = el('label', undefined, 'check-tile' + (op.disabled ? ' is-disabled' : ''));
      const cb = el('input');
      cb.type = 'checkbox';
      cb.name = 'grant-perm';
      cb.value = op.id;
      cb.checked = op.defaultChecked;
      cb.disabled = op.disabled;
      const text = el('span', undefined, 'check-tile-text');
      text.append(el('strong', op.title), el('small', op.sub));
      label.append(cb, text);
      opsWrap.append(label);
    }
    function refreshOperations() {
      const checked = [...scopeWrap.querySelectorAll('[name="grant-account"]:checked:not(:disabled)')];
      const ids = new Set(checked.map(input => input.value));
      opsWrap.hidden = !ids.size;
      const supported = new Set(accts.filter(a => ids.has(a.id)).flatMap(a => a.capabilities));
      for (const cb of opsWrap.querySelectorAll('input')) {
        if (!['reply', 'comment'].includes(cb.value)) continue;
        cb.disabled = writeBlocked || !supported.has(cb.value);
        if (cb.disabled) cb.checked = false;
        const label = cb.closest('label');
        label.classList.toggle('is-disabled', cb.disabled);
        label.querySelector('small').textContent = cb.disabled && !writeBlocked
          ? 'Unavailable for these accounts' : opsMeta.find(op => op.id === cb.value).sub;
      }
    }
    scopeWrap.addEventListener('change', refreshOperations);
    refreshOperations();

    const submitBtn = el('button', 'Create scoped grant', 'btn btn-primary');
    submitBtn.type = 'submit';
    submitBtn.disabled = !accts.length && editor.panel.hidden;

    const durationField = el('label', 'Access duration', 'field');
    const duration = el('select');
    duration.id = 'grant-duration';
    for (const [value, title] of [[0, 'Until revoked'], [3600, '1 hour'], [7200, '2 hours'], [86400, '1 day'], [604800, '7 days'], [2592000, '30 days']]) {
      if (state.status?.team && (!value || value > state.status.team.max_seconds)) continue;
      duration.add(new Option(title, value));
    }
    durationField.append(duration);
    if (state.status?.team) durationField.append(el('small', 'Team policy limits access to approved connectors and time-limited read-only grants.', 'field-hint'));
    const readDraft = () => {
      const accounts = [...form.querySelectorAll('[name="grant-account"]:checked:not(:disabled)')].map(i => i.value);
      const permissions = [...form.querySelectorAll('[name="grant-perm"]:checked:not(:disabled)')].map(i => i.value);
      const access = editor.read();
      const restrictions = {};
      for (const account of accounts) {
        const value = limitInputs.get(account)?.value.trim();
        if (value) restrictions[account] = value.split(',').map(x => x.trim());
      }
      return { accounts, permissions:accounts.length ? permissions : [], restrictions, duration:Number(duration.value), access };
    };
    const settings = () => {
      const policy = readDraft();
      const {accounts, permissions, access} = policy;
      if (!accounts.length && !hasAccess(access)) throw new Error('Select at least one account, agent or tool to share.');
      if (accounts.length && !permissions.length) throw new Error('Select at least one operation.');
      if (accounts.length && !permissions.includes('read') && permissions.some(op => ['reply', 'comment'].includes(op))) {
        throw new Error('Select read to let Hitch verify the destination of proposed replies and comments.');
      }
      return policy;
    };
    const profileBox = el('details', undefined, 'profile-box');
    profileBox.append(el('summary', 'Permission profiles'));
    const controls = el('div', undefined, 'stack');
    const profileSelect = el('select');
    profileSelect.id = 'profile-select';
    profileSelect.setAttribute('aria-label', 'Saved profile');
    const remove = actionButton('Delete profile', async () => {
      const name = profileSelect.value;
      if (!name || !await askConfirm({ title: 'Delete ' + name + '?', bodyNodes: [el('p', 'Existing grants will keep their permissions.')], confirmText: 'Delete profile', danger: true })) return;
      if (!form.isConnected || profileSelect.value !== name) return;
      await ownerCall('delete_profile', { name });
      await refreshOwnerData();
    });
    remove.id = 'remove-profile';
    remove.disabled = true;
    profileSelect.addEventListener('change', () => {
      const selected = state.profiles.find(p => p.name === profileSelect.value);
      remove.disabled = !selected;
      if (!selected) return;
      for (const cb of form.querySelectorAll('[name="grant-account"]')) {
        cb.checked = selected.accounts.includes(cb.value);
        cb.dispatchEvent(new Event('change'));
        const input = limitInputs.get(cb.value);
        if (input) input.value = (selected.restrictions?.[cb.value] || []).join(', ');
      }
      refreshOperations();
      for (const cb of form.querySelectorAll('[name="grant-perm"]')) cb.checked = !cb.disabled && selected.permissions.includes(cb.value);
      editor.apply(selected.access || {});
      duration.value = String(selected.duration);
      if (!duration.value) duration.add(new Option(selected.duration + ' seconds', selected.duration, true, true));
    });
    const profileName = el('input');
    profileName.placeholder = 'New profile name';
    profileName.maxLength = 80;
    profileName.setAttribute('aria-label', 'New profile name');
    const save = actionButton('Save current permissions', async button => {
      const name = profileName.value.trim();
      if (!name) {
        profileName.focus();
        throw new Error('Enter a name for this permission profile.');
      }
      const policy = settings();
      const done = setBusy(button, true, 'Saving…');
      try {
        await ownerCall('save_profile', { name, ...policy });
        if (!state.profiles.some(p => p.name === name)) state.profiles.push({ name, ...policy });
        if (form.isConnected) {
          refreshProfileOptions(name);
          if (profileName.value.trim() === name) profileName.value = '';
        }
        showNotice('Profile saved. Apply it to another client whenever you like.', 'success');
      } finally { done(); }
    });
    controls.append(profileSelect, remove, profileName, save);
    profileBox.append(controls);
    scopeWrap.append(el('small', 'Enter IDs separated by commas. Blank shares the whole account. Folders include direct children only.', 'field-hint'));
    form.append(nameField, profileBox, scopeWrap, opsWrap, editor.panel, durationField);
    form.append(draftSummary(ui, form, nameInput, readDraft), submitBtn);
    form.addEventListener('submit', event => {
      event.preventDefault();
      runWithNotice(async () => {
        const name = nameInput.value.trim();
        if (!name) {
          nameInput.focus();
          throw new Error('Enter a client name for this grant.');
        }
        const policy = settings();
        const { accounts: selectedAccts, permissions: selectedPerms } = policy;
        const done = setBusy(submitBtn, true, 'Creating…');
        try {
          if (hasAccess(policy.access) && (!await confirmAccess(ui, name, policy.access, {policy}) || !form.isConnected)) return;
          const created = await ownerCall('grant', {
            name,
            ...policy
          });
          state.lastCreatedGrant = {
            id: created.id,
            name,
            token: created.token,
            accounts: selectedAccts,
            permissions: selectedPerms
          };
          nameInput.value = '';
          builderSignature = null;
          await refreshOwnerData();
          byId('token-reveal-slot').scrollIntoView({block:'center'});
          showNotice('Scoped grant "' + name + '" created. Copy or load it now — the token is shown once.', 'success');
        } finally {
          done();
        }
      });
    });

    builder.append(form);
  }

  /* -------------------- Tab 3: Unified Inbox -------------------- */
  function clearClientSession(keepInput) {
    state.clientWatch?.abort();
    state.clientWatch = null;
    state.clientEpoch++;
    state.searchEpoch++;
    state.detailEpoch++;
    state.clientToken = '';
    state.clientId = '';
    state.clientExpires = null;
    state.clientAccounts = [];
    state.cursors = {};
    state.lastQuery = '';
    state.activeItemKey = '';

    if (!keepInput) {
      byId('token').value = '';
      byId('token').type = 'password';
      byId('toggle-client-token').textContent = 'Show';
    }
    byId('q').value = '';
    byId('exact-read').hidden = true;
    byId('exact-account').replaceChildren();
    byId('exact-id').value = '';
    byId('client-connected-pill').textContent = '';
    byId('clear-client').hidden = true;
    byId('filters-wrap').hidden = true;
    byId('filters').replaceChildren();
    byId('searchForm').hidden = true;
    byId('statuses').replaceChildren();
    byId('more-slot').replaceChildren();
    byId('detail').replaceChildren();
    renderInboxEmptyState();
  }

  function renderInboxEmptyState() {
    const results = byId('results');
    results.replaceChildren();

    if (isPreview) {
      const card = el('div', undefined, 'empty-card');
      card.append(
        el('h2', 'Unified inbox runs on a live or demo broker'),
        el('p', 'Start hitch --demo locally, unlock Hitch, and click "Explore Work AI in Inbox" to search across accounts.'),
        el('code', 'hitch --demo', 'token-reveal-code')
      );
      results.append(card);
      return;
    }

    const empty = el('div', undefined, 'empty-card');
    empty.append(
      el('h2', 'Connect a client grant to see your accounts.'),
      el('p', 'Paste an emcp_… token above, or create a scoped grant in App access.')
    );
    const btnRow = el('div', undefined, 'row-wrap');
    const accessBtn = el('button', 'Open App access', 'btn btn-secondary');
    accessBtn.type = 'button';
    accessBtn.addEventListener('click', () => setTab('access'));
    btnRow.append(accessBtn);
    empty.append(btnRow);
    results.append(empty);
  }

  function renderInboxQuickGrants() {
    const row = byId('inbox-quick-grants');
    row.replaceChildren();
    const previewNote = byId('inbox-preview-note');
    previewNote.replaceChildren();
    const grantBar = byId('grant-connect-form').closest('.grant-bar');
    if (grantBar) grantBar.hidden = isPreview;

    if (isPreview || !state.ownerToken || !state.status?.demo) {
      row.hidden = true;
      return;
    }

    row.hidden = false;
    row.append(el('span', 'Demo shortcuts', 'field-hint'));
    const workBtn = el('button', 'Load Work AI (demo)', 'btn btn-secondary btn-sm');
    workBtn.type = 'button';
    workBtn.addEventListener('click', () => runWithNotice(async () => {
      const done = setBusy(workBtn, true, 'Loading…');
      try { await launchDemoGrant('work'); } finally { done(); }
    }));
    const personalBtn = el('button', 'Load Personal AI (demo)', 'btn btn-secondary btn-sm');
    personalBtn.type = 'button';
    personalBtn.addEventListener('click', () => runWithNotice(async () => {
      const done = setBusy(personalBtn, true, 'Loading…');
      try { await launchDemoGrant('personal'); } finally { done(); }
    }));
    row.append(workBtn, personalBtn);
  }

  function renderInboxFilters() {
    const wrap = byId('filters-wrap');
    const container = byId('filters');
    container.replaceChildren();

    if (!state.clientAccounts.length) {
      byId('clear-client').hidden = !state.clientId;
      wrap.hidden = true;
      byId('searchForm').hidden = true;
      return;
    }

    wrap.hidden = false;
    byId('searchForm').hidden = !state.clientAccounts.some(a => a.allowed_operations.includes('search'));
    const readable = state.clientAccounts.filter(a => a.allowed_operations.includes('read'));
    byId('exact-read').hidden = !readable.length || !byId('searchForm').hidden;
    byId('exact-account').replaceChildren(...readable.map(a => new Option(a.label + ' · ' + a.identity, a.id)));
    byId('clear-client').hidden = false;
    byId('client-connected-pill').textContent = 'Connected · ' + state.clientAccounts.length + (state.clientAccounts.length === 1 ? ' account' : ' accounts');

    const labels = state.clientAccounts.map(account => account.label);
    for (const acct of state.clientAccounts) {
      const meta = providerMeta(acct.provider);
      const pill = el('label', undefined, 'filter-pill');
      const cb = el('input');
      cb.type = 'checkbox';
      cb.value = acct.id;
      cb.disabled = !acct.allowed_operations.includes('search');
      cb.checked = !cb.disabled;
      cb.setAttribute('aria-label', [acct.label, acct.identity, meta.name, acct.mode].join(' · '));
      cb.addEventListener('change', () => runWithNotice(() => searchInbox(false)));
      const identity = labels.indexOf(acct.label) !== labels.lastIndexOf(acct.label)
        ? acct.identity : acct.mode;
      pill.append(cb, makeIcon(meta.icon), el('span', acct.label + ' · ' + identity));
      pill.title = [acct.identity, meta.name, acct.mode].join(' · ');
      container.append(pill);
    }
  }

  function selectedFilterIds() {
    return [...byId('filters').querySelectorAll('input:checked')].map(i => i.value);
  }

  async function watchClient(session, signal) {
    while (!signal.aborted) {
      try {
        const fresh = await clientCall('watch', {}, signal);
        if (signal.aborted) return;
        state.clientHeartbeat = Date.now();
        enforceTimeout();
        if (fresh.id !== session.id || JSON.stringify(fresh.accounts) !== JSON.stringify(session.accounts)) {
          clearClientSession(false);
          showNotice('Access changed. Reconnect to reload the inbox.', 'warn');
          return;
        }
      } catch (error) {
        if (signal.aborted || error instanceof StaleSession) return;
        state.clientHeartbeat = 0;
        await new Promise(resolve => setTimeout(resolve, 4000));
      }
    }
  }

  async function connectClientGrant(explicitToken) {
    const token = (explicitToken !== undefined ? explicitToken : byId('token').value).trim();
    if (!token) {
      byId('token').focus();
      throw new Error('Enter a client grant token first.');
    }
    const btn = byId('connect');
    const done = setBusy(btn, true, 'Connecting…');
    clearClientSession(true);
    state.clientToken = token;
    try {
      const session = await clientCall('session');
      state.clientId = session.id;
      state.clientExpires = session.ends_at;
      state.clientAccounts = session.accounts;
      state.clientHeartbeat = Date.now();
      state.clientWatch = new AbortController();
      watchClient(session, state.clientWatch.signal);
      lastInteraction = Date.now();
      renderInboxFilters();
      if (!byId('searchForm').hidden) await searchInbox(false);
      else byId('results').replaceChildren(el('p', state.clientAccounts.length
        ? 'Search is off for this grant. Open an item using its exact provider ID.'
        : 'Connected. This grant has no account access. Use it in your app for the agents or tools you selected.', 'empty-card'));
    } catch (err) {
      if (!(err instanceof StaleSession)) {
        clearClientSession(false);
      }
      throw err;
    } finally {
      done();
    }
  }

  async function searchInbox(more = false) {
    const generation = ++state.searchEpoch;
    const q = byId('q').value;
    const ids = selectedFilterIds();
    const resultsEl = byId('results');
    const moreSlot = byId('more-slot');

    if (q !== state.lastQuery) more = false;
    if (!more) {
      state.detailEpoch++;
      state.activeItemKey = '';
      byId('detail').replaceChildren();
      state.cursors = {};
      resultsEl.replaceChildren();
      moreSlot.replaceChildren();
      byId('statuses').replaceChildren();
    }
    state.lastQuery = q;

    const selected = more ? ids.filter(id => state.cursors[id]) : ids;
    const searchBtn = byId('search-submit');
    const restoreSearch = setBusy(searchBtn, true, 'Searching…');
    try {
      const data = await clientCall('search', { query: q, accounts: selected, cursors: state.cursors });
      if (generation !== state.searchEpoch) throw new StaleSession();

      const statusesEl = byId('statuses');
      if (!more) statusesEl.replaceChildren();
      const okRow = statusesEl.querySelector('.statuses-ok-row') || el('div', undefined, 'statuses-ok-row');

      for (const s of data.accounts || []) {
        if (s.status === 'ok') state.cursors[s.account_id] = s.cursor;
        for (const old of statusesEl.querySelectorAll('[data-status-id]')) {
          if (old.dataset.statusId === s.account_id) old.remove();
        }
        const acct = state.clientAccounts.find(x => x.id === s.account_id);
        const label = acct?.label || s.account_id;
        if (s.status === 'ok') {
          const ok = el('span', label + ' · ok', 'pill pill-ok');
          ok.dataset.statusId = s.account_id;
          okRow.append(ok);
        } else {
          const msg = label + ' — ' + s.status + (s.reason ? ' · ' + s.reason : '');
          const issue = el('div', msg, 'alert-warning');
          issue.dataset.statusId = s.account_id;
          statusesEl.append(issue);
        }
      }
      if (okRow.childElementCount) statusesEl.append(okRow);

      const seen = new Set([...resultsEl.querySelectorAll('.message-card')].map(c => c.dataset.itemKey));
      for (const item of data.items || []) {
        const meta = providerMeta(item.provider);
        const itemKey = item.account_id + '::' + item.native_id;
        if (seen.has(itemKey)) continue;
        seen.add(itemKey);
        const card = el('article', undefined, 'message-card' + (state.activeItemKey === itemKey ? ' is-active' : ''));
        card.dataset.itemKey = itemKey;
        const stamp = Date.parse(item.date);
        card.dataset.stamp = Number.isNaN(stamp) ? '-Infinity' : String(stamp);

        const top = el('div', undefined, 'message-card-top');
        const source = el('span', undefined, 'message-source');
        const origin = [item.account_label, item.account_identity, meta.name, item.mode].filter(Boolean);
        source.append(makeIcon(meta.icon), el('span', origin.join(' · ')));
        top.append(source, el('time', formatDate(item.date), 'message-date'));

        const excerpt = (item.summary || '').slice(0, 220);
        const openBtn = el('button', 'Open item', 'btn btn-secondary btn-sm');
        openBtn.type = 'button';
        openBtn.addEventListener('click', () => runWithNotice(() => openInboxItem(item, openBtn)));

        const foot = el('div', undefined, 'row-between');
        foot.append(el('span', item.sender || '', 'message-sender'));
        if (state.clientAccounts.find(a => a.id === item.account_id)?.allowed_operations.includes('read')) foot.append(openBtn);
        else foot.append(el('span', 'Search only', 'pill'));

        card.append(top, el('h3', item.title), el('p', excerpt, 'message-excerpt'), foot);
        const older = [...resultsEl.children].find(row => Number(row.dataset.stamp) < Number(card.dataset.stamp));
        resultsEl.insertBefore(card, older || null);
      }

      resultsEl.querySelector('.empty-card')?.remove();
      if (!seen.size) {
        const empty = el('div', undefined, 'empty-card');
        empty.append(el('p', Object.values(state.cursors).some(Boolean) ? 'No permitted items on this page. Try the next page.' :
          !ids.length ? 'Choose an account to search.' : 'No matching items in selected accounts.'));
        if (q.trim()) {
          const clearQ = el('button', 'Clear search filter', 'btn btn-secondary btn-sm');
          clearQ.type = 'button';
          clearQ.addEventListener('click', () => {
            byId('q').value = '';
            runWithNotice(() => searchInbox(false));
          });
          empty.append(clearQ);
        }
        resultsEl.append(empty);
      }

      moreSlot.replaceChildren();
      if (Object.values(state.cursors).some(Boolean)) {
        const moreBtn = el('button', 'Load next results', 'btn btn-secondary');
        moreBtn.id = 'more';
        moreBtn.type = 'button';
        moreBtn.addEventListener('click', () => runWithNotice(() => searchInbox(true)));
        moreSlot.append(moreBtn);
      }
    } finally {
      restoreSearch();
    }
  }

  async function openInboxItem(item, triggerBtn) {
    const generation = ++state.detailEpoch;
    const epoch = state.clientEpoch;
    const detailRoot = byId('detail');
    const restoreBtn = setBusy(triggerBtn, true, 'Opening…');

    detailRoot.replaceChildren(el('div', 'Loading item…', 'reader-card muted'));
    try {
      const a = await clientCall('read', { account_id: item.account_id, native_id: item.native_id });
      if (generation !== state.detailEpoch || epoch !== state.clientEpoch) throw new StaleSession();

      state.activeItemKey = item.account_id + '::' + item.native_id;
      for (const c of byId('results').querySelectorAll('.message-card')) {
        c.classList.toggle('is-active', c.dataset.itemKey === state.activeItemKey);
      }

      detailRoot.replaceChildren();
      const card = el('article', undefined, 'reader-card');
      const meta = providerMeta(a.provider);

      const top = el('div', undefined, 'row-between');
      const badge = el('span', undefined, 'pill pill-navy');
      badge.append(makeIcon(meta.icon), el('span', [a.account_label, a.account_identity, a.mode].filter(Boolean).join(' · ')));
      const closeBtn = el('button', 'Close', 'btn btn-ghost btn-sm');
      closeBtn.type = 'button';
      closeBtn.addEventListener('click', () => {
        state.detailEpoch++;
        state.activeItemKey = '';
        detailRoot.replaceChildren();
        for (const c of byId('results').querySelectorAll('.message-card')) c.classList.remove('is-active');
        if (triggerBtn?.isConnected) triggerBtn.focus();
      });
      top.append(badge, closeBtn);

      card.append(top, el('h2', a.title));

      const metaRow = el('div', undefined, 'row-wrap');
      if (a.sender) metaRow.append(el('span', 'From ' + a.sender, 'field-hint'));
      if (a.date) metaRow.append(el('span', formatDate(a.date), 'field-hint'));
      const link = sourceLink(a.url, 'btn btn-ghost btn-sm');
      if (link) metaRow.append(link);
      if (metaRow.childElementCount) card.append(metaRow);

      if (a.reply_to && a.reply_to !== a.sender) {
        card.append(el('div', 'Replies go to ' + a.reply_to + ', which differs from the sender.', 'alert-warning'));
      }

      card.append(el('div', a.summary || '', 'reader-body'));

      const cap = a.kind === 'issue' ? 'comment' : 'reply';
      const acctInfo = state.clientAccounts.find(x => x.id === a.account_id);
      if (acctInfo?.allowed_operations?.includes(cap)) {
        const composer = el('div', undefined, 'reader-composer');
        const textarea = el('textarea');
        textarea.placeholder = 'Write a reply or comment…';
        textarea.setAttribute('aria-label', 'Reply or comment body');
        textarea.maxLength = 20000;
        const receipt = el('div', undefined, 'proposal-receipt row-wrap');
        receipt.setAttribute('role', 'status');
        receipt.hidden = true;

        const sendBtn = el('button', 'Request approval', 'btn btn-primary');
        sendBtn.type = 'button';
        sendBtn.addEventListener('click', () => runWithNotice(async () => {
          if (epoch !== state.clientEpoch || generation !== state.detailEpoch) throw new StaleSession();
          const bodyVal = textarea.value;
          if (!bodyVal.trim()) {
            textarea.focus();
            throw new Error('Enter a reply or comment to request approval.');
          }
          const doneSend = setBusy(sendBtn, true, 'Submitting…');
          try {
            const result = await clientCall('propose_action', {
              account_id: a.account_id,
              native_id: a.native_id,
              action: cap,
              body: bodyVal
            });
            if (textarea.value === bodyVal) textarea.value = '';
            const expires = new Date(result.expires * 1000).toLocaleTimeString();
            receipt.replaceChildren(el('span', 'Review requested for ' + result.from_identity + ' · Deadline ' + expires, 'field-hint'));
            if (state.ownerToken) receipt.append(actionButton('Open Activity', () => setTab('activity'), 'inline-action'));
            receipt.hidden = false;
            showNotice(result.status, 'success');
            if (state.ownerToken) {
              refreshOwnerData().catch(() => {});
            }
          } finally {
            doneSend();
          }
        }));

        composer.append(
          el('span', cap === 'comment' ? 'Propose issue comment' : 'Propose reply', 'field'),
          textarea,
          el('span', 'The owner has up to 15 minutes to review this draft in Activity before it expires.', 'field-hint'),
          sendBtn, receipt
        );
        card.append(composer);
      } else {
        const roNote = el('div', undefined, 'reader-composer');
        roNote.append(
          el('span', 'This account or grant has read-only access to the item.', 'field-hint')
        );
        card.append(roNote);
      }

      detailRoot.append(card);
      if (window.innerWidth <= 960) {
        card.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'nearest' });
      }
    } catch (error) {
      if (generation === state.detailEpoch && epoch === state.clientEpoch) detailRoot.replaceChildren();
      throw error;
    } finally {
      restoreBtn();
    }
  }

  byId('token').addEventListener('input', () => {
    clearClientSession(true);
    clearNotice();
  });

  byId('toggle-client-token').addEventListener('click', () => {
    const input = byId('token');
    const btn = byId('toggle-client-token');
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.textContent = show ? 'Hide' : 'Show';
  });

  byId('grant-connect-form').addEventListener('submit', event => {
    event.preventDefault();
    runWithNotice(() => connectClientGrant());
  });

  byId('connect').addEventListener('click', () => runWithNotice(() => connectClientGrant()));
  byId('clear-client').addEventListener('click', () => {
    clearClientSession(false);
    clearNotice();
  });

  byId('searchForm').addEventListener('submit', event => {
    event.preventDefault();
    runWithNotice(() => searchInbox(false));
  });
  byId('exact-read').addEventListener('submit', event => {
    event.preventDefault();
    runWithNotice(() => openInboxItem({ account_id: byId('exact-account').value, native_id: byId('exact-id').value.trim() }, event.submitter));
  });

  /* -------------------- Activity -------------------- */
  const draftOutcomes = {
    target_changed: 'The target changed. Hitch did not send the draft. Review the latest source before drafting again.',
    target_unverified: 'Hitch could not verify the destination and did not send the draft. Check the source before drafting again.',
    uncertain_or_failed: 'Delivery could not be confirmed. Check the original account before retrying to avoid a duplicate.',
    cancelled: 'The request was cancelled. Check the app’s access and the approval deadline.'
  };

  function renderApprovals() {
    const actions = byId('approvals-actions');
    const ws = byId('approvals-workspace');

    if (isPreview || !state.ownerToken) {
      actions.hidden = true;
      ws.hidden = true;
      return;
    }

    actions.hidden = false;
    ws.hidden = false;

    const pendingList = byId('pending-list');
    const count = state.pending.length + pendingTasks().length;
    byId('pending-count').textContent = count + ' pending';
    renderTasks(ui);

    if (!count) {
      const empty = el('div', undefined, 'empty-card');
      empty.append(
        el('h3', 'No pending actions'),
        el('p', 'Requests from your apps and proposed replies or comments appear here for review.')
      );
      pendingList.append(empty);
    }

    for (const p of state.pending) {
      const pv = typeof p.preview === 'string' ? JSON.parse(p.preview || '{}') : (p.preview || {});
      const card = el('article', undefined, 'proposal-card');
      card.dataset.proposalId = p.id;

      const head = el('div', undefined, 'row-between');
      const badges = el('div', undefined, 'row-wrap');
      badges.append(
        el('span', p.action, 'pill pill-cobalt'),
        el('strong', p.label),
        el('span', p.mode, 'pill ' + (p.mode === 'demo' ? 'pill-demo' : 'pill-ok'))
      );
      head.append(badges, el('span', p.identity, 'field-hint'));

      const meta = el('dl', undefined, 'proposal-meta');
      meta.append(
        el('dt', 'App'), el('dd', p.grant_name),
        el('dt', 'Expires'), el('dd', new Date(p.expires * 1000).toLocaleTimeString()),
        el('dt', 'Target'), el('dd', pv.title || p.native_id),
        el('dt', 'Recipient'), el('dd', pv.recipient || 'Unknown'),
        el('dt', 'Source ID'), el('dd', p.native_id)
      );
      const link = sourceLink(pv.url);
      if (link) {
        const source = el('dd');
        source.append(link);
        meta.append(el('dt', 'Original'), source);
      }

      card.append(head, meta);

      const warning = p.action === 'reply' && pv.sender && pv.recipient && pv.sender !== pv.recipient
        ? el('div', 'Replies go to ' + pv.recipient + ', which differs from the sender ' + pv.sender + '.', 'alert-warning')
        : null;
      if (warning) card.append(warning);

      card.append(el('p', p.body, 'proposal-body'));

      const btnRow = el('div', undefined, 'row-wrap');
      const approveBtn = el('button', 'Approve ' + p.action, 'btn btn-primary');
      approveBtn.type = 'button';
      if (p.mode === 'live' && !state.status?.live_writes) {
        approveBtn.disabled = true;
        card.append(el('p', 'Hitch is running in read-only mode. You can still reject this draft.', 'alert-info'));
      }
      approveBtn.addEventListener('click', () => runWithNotice(async () => {
        const bodyNodes = [
          el('p', (p.mode === 'demo' ? 'Simulate' : 'Send') + ' this ' + p.action + ' from ' + p.identity + '?'),
          meta.cloneNode(true)
        ];
        if (warning) bodyNodes.push(warning.cloneNode(true));
        bodyNodes.push(el('div', p.body, 'proposal-body'));
        if (p.mode === 'demo') bodyNodes.push(el('p', 'This demo sends no external messages.', 'alert-info'));

        const ok = await askConfirm({
          title: 'Approve ' + p.action + '?',
          proposalId: p.id,
          bodyNodes,
          confirmText: 'Confirm approve',
          danger: false
        });
        if (!ok) return;
        const done = setBusy(approveBtn, true, 'Approving…');
        try {
          const res = await ownerCall('approve', { id: p.id });
          await refreshOwnerData();
          const tone = res.status === 'sent' || res.status === 'simulated' ? 'success' : 'warn';
          showNotice(draftOutcomes[res.status] || res.status, tone);
        } finally {
          done();
        }
      }));

      const rejectBtn = el('button', 'Reject', 'btn btn-danger-outline');
      rejectBtn.type = 'button';
      rejectBtn.addEventListener('click', () => runWithNotice(async () => {
        const ok = await askConfirm({
          title: 'Reject pending ' + p.action + '?',
          proposalId: p.id,
          bodyNodes: [
            el('p', 'Reject and delete the draft from ' + p.identity + '?'),
            meta.cloneNode(true), el('div', p.body, 'proposal-body')
          ],
          confirmText: 'Confirm reject',
          danger: true
        });
        if (!ok) return;
        const done = setBusy(rejectBtn, true, 'Rejecting…');
        try {
          const res = await ownerCall('reject', { id: p.id });
          await refreshOwnerData();
          showNotice(res.status, 'info');
        } finally {
          done();
        }
      }));

      btnRow.append(approveBtn, rejectBtn);
      card.append(btnRow);
      pendingList.append(card);
    }

    const auditList = byId('audit-list');
    auditList.replaceChildren();
    byId('audit-count').textContent = state.audit.length + ' events';

    if (!state.audit.length) {
      auditList.append(el('p', 'No audit events recorded yet.', 'muted'));
    } else {
      for (const e of state.audit) {
        const row = el('div', undefined, 'audit-row');
        const main = el('div', undefined, 'audit-main');
        const who = (e.grant_name || e.grant_id) + ' → ' + (e.account_label || e.account_id || 'broker');
        main.append(el('strong', who), el('span', e.at, 'audit-time'));

        const outcomeTone = ['ok', 'sent', 'simulated'].includes(e.outcome)
          ? 'pill-ok'
          : e.outcome === 'proposed'
            ? 'pill-cobalt'
            : 'pill-warn';
        const tags = el('div', undefined, 'row-wrap');
        tags.append(el('span', e.event + ' → ' + e.outcome, 'pill ' + outcomeTone));
        row.append(main, tags);
        auditList.append(row);
      }
    }
  }

  byId('refresh-approvals').addEventListener('click', () => runWithNotice(async () => {
    const done = setBusy(byId('refresh-approvals'), true, 'Refreshing…');
    try { await refreshOwnerData(); } finally { done(); }
  }));

  byId('purge-expired').addEventListener('click', () => runWithNotice(async () => {
    const btn = byId('purge-expired');
    const done = setBusy(btn, true, 'Purging…');
    try {
      const counts = await ownerCall('purge', {});
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      await refreshOwnerData();
      showNotice('Purged ' + total + ' expired record(s).', 'success');
    } finally {
      done();
    }
  }));

  /* -------------------- Global Copy Endpoint & Init -------------------- */
  let epCopyTimer;
  byId('copy-endpoint').addEventListener('click', async () => {
    const cap = byId('copy-endpoint').querySelector('span');
    await copyText(endpointUrl, cap, byId('endpointUrl'));
    clearTimeout(epCopyTimer);
    epCopyTimer = setTimeout(() => { cap.textContent = 'Copy'; }, 2200);
  });

  function actionButton(label, action, className = 'btn btn-secondary btn-sm') {
    const button = el('button', label, className);
    button.type = 'button';
    button.addEventListener('click', () => runWithNotice(() => action(button)));
    return button;
  }

  function revealEntry(tab, key, id) {
    setTab(tab);
    if (tab === 'accounts' && accountFilter.value) {
      accountFilter.value = '';
      renderDirectory();
    }
    const toolSearch = byId('source-list').querySelector('input[type="search"]');
    if (tab === 'tools' && toolSearch?.value) {
      toolSearch.value = '';
      toolSearch.dispatchEvent(new Event('input'));
    }
    const node = [...document.querySelectorAll('[data-grant-id], [data-account-id], [data-agent-id], [data-tool-id]')].find(entry => entry.dataset[key] === id);
    if (node) {
      node.tabIndex = -1;
      node.focus();
      node.scrollIntoView({ block: 'center' });
    }
  }

  byId('add-connection').addEventListener('click', () => openGallery(ui));
  byId('event-inboxes').addEventListener('click', () => openEvents(ui));
  byId('api-builder').addEventListener('click', () => openBuilder(ui));
  byId('transfer-setup').addEventListener('click', () => openPortable(ui));
  function renderOverview() {
    byId('add-connection').hidden = isPreview || !state.ownerToken || !state.hitch?.connection_library;
    const flagged = state.hitch?.events?.pending || 0;
    byId('event-inboxes').textContent = 'Event inboxes' + (flagged ? ' · ' + flagged + ' flagged' : '');
    byId('overview-setup').hidden = byId('transfer-setup').hidden = isPreview || !state.ownerToken || !state.hitch?.configurable;
    overview(ui, providerMeta, state.pending.length + pendingTasks().length);
  }

  byId('revoke-all').addEventListener('click', () => runWithNotice(async () => {
    const confirmed = await askConfirm({
      title: 'Revoke all access?',
      bodyNodes: [el('p', 'This cancels pending approvals and ends every client grant. Clients will need fresh authorisation. Accounts stay connected. Already dispatched requests may still finish.')],
      confirmText: 'Revoke every grant', danger: true
    });
    if (!confirmed) return;
    await ownerCall('revoke_all', { confirm: true });
    clearClientSession(false);
    state.lastCreatedGrant = null;
    if (state.hitch) state.hitch.tasks = [];
    state.grants.forEach(g => { g.revoked = 1; });
    state.pending = [];
    renderAll();
    await refreshOwnerData();
    showNotice('All client access revoked.', 'success');
  }));

  const finder = byId('find-dialog');
  const findInput = byId('find-input');
  function updateFind() {
    const query = findInput.value.trim().toLowerCase();
    const choices = Object.entries(TAB_MAP).map(([key, tab]) => [byId(tab.btnId).innerText, () => setTab(key)]);
    if (!byId('add-connection').hidden) choices.push(['Add connection', () => openGallery(ui)]);
    for (const a of isPreview ? state.previewAccounts : state.accounts) {
      choices.push([a.label + ' · ' + a.identity, () => revealEntry('accounts', 'accountId', a.id)]);
    }
    for (const g of isPreview ? state.previewGrants : state.grants) {
      choices.push([g.name + (g.revoked ? ' · Revoked' : g.expired ? ' · Expired' : ' · App access'), () => revealEntry('access', 'grantId', g.id)]);
    }
    for (const agent of state.hitch?.agents || []) {
      choices.push([agent.label + ' · Agent', () => revealEntry('agents', 'agentId', agent.id)]);
    }
    for (const tool of state.hitch?.tools || []) {
      choices.push([tool.label + ' · ' + tool.name, () => revealEntry('tools', 'toolId', tool.id)]);
    }
    const results = choices.filter(([label]) => label.toLowerCase().includes(query)).slice(0, 15);
    if (query && state.clientToken && !byId('searchForm').hidden) results.push(['Search inbox for “' + findInput.value + '”', async () => {
      setTab('inbox');
      byId('q').value = findInput.value;
      await searchInbox();
    }]);
    byId('find-results').replaceChildren(...results.map(([label, go]) => actionButton(label, () => {
      finder.close();
      return go();
    }, 'btn btn-ghost')));
    if (!results.length) byId('find-results').append(el('p', 'No matching items. Try a different name.'));
  }
  byId('find').addEventListener('click', () => {
    findInput.value = '';
    updateFind();
    finder.showModal();
    findInput.focus();
  });
  byId('find-close').addEventListener('click', () => finder.close());
  findInput.addEventListener('input', updateFind);
  findInput.addEventListener('keydown', event => {
    if (event.key === 'Enter') byId('find-results').querySelector('button')?.click();
  });
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && !document.querySelector('dialog[open]')) {
      event.preventDefault();
      byId('find').click();
    }
  });
  function applyTheme(dark) {
    document.documentElement.classList.toggle('dark', dark);
    byId('theme').setAttribute('aria-pressed', String(dark));
    const theme = byId('theme');
    theme.title = dark ? 'Light mode' : 'Dark mode';
    theme.setAttribute('aria-label', theme.title);
    theme.replaceChildren(glyph(dark ? 'sun' : 'moon'));
  }
  applyTheme(matchMedia('(prefers-color-scheme: dark)').matches);
  byId('theme').addEventListener('click', () => applyTheme(!document.documentElement.classList.contains('dark')));

  let lastInteraction = Date.now();
  let syncing = false;
  let syncError = false;
  function enforceTimeout() {
    if ((state.ownerToken || state.clientToken) && Date.now() - lastInteraction >= 15 * 60000) {
      lockOwner(false);
      showNotice('Settings locked after 15 minutes of inactivity.');
    }
    if (state.clientExpires && state.clientExpires * 1000 <= Date.now()) {
      clearClientSession(false);
      showNotice('Client grant expired.', 'warn');
    }
  }
  for (const event of ['keydown', 'pointerdown', 'wheel', 'input']) document.addEventListener(event, () => {
    enforceTimeout();
    lastInteraction = Date.now();
  }, { capture: true, passive: true });
  async function syncWorkspace(event) {
    enforceTimeout();
    if (syncing || document.hidden || isPreview || (!state.ownerToken && !state.clientToken)) return;
    const now = Date.now();
    // Healthy watches already notify on changes. Reconcile on visibility,
    // time-based expiration, or a watch that missed its 20-second heartbeat.
    const force = Boolean(event) || syncError;
    const expired = [...state.pending, ...pendingTasks()].some(p => p.expires * 1000 <= now) ||
      state.grants.some(g => !g.revoked && !g.expired && g.ends_at && g.ends_at * 1000 <= now);
    syncing = true;
    try {
      if (state.clientToken && state.clientId && (force || now - state.clientHeartbeat > 25000)) {
        const session = await clientCall('session');
        state.clientHeartbeat = Date.now();
        if (session.id !== state.clientId || JSON.stringify(session.accounts) !== JSON.stringify(state.clientAccounts)) {
          clearClientSession(false);
          showNotice('Permissions changed. Reconnect to reload the inbox.');
        }
      }
      if (state.ownerToken && (force || expired || now - state.ownerHeartbeat > 25000)) await refreshOwnerData(true);
      if (syncError) showNotice('Hitch reconnected.', 'success');
      syncError = false;
    } catch (error) {
      if (error instanceof StaleSession) return;
      if (!syncError) showNotice(error instanceof TypeError ? 'Hitch unavailable. Retrying automatically…' : error.message, 'warn');
      syncError = error instanceof TypeError;
    } finally { syncing = false; }
  }
  setInterval(syncWorkspace, 4000);
  document.addEventListener('visibilitychange', syncWorkspace);
  window.addEventListener('pagehide', () => { if (!isPreview) lockOwner(false); });

  const ui = {
    state, isPreview, actionButton, ownerCall, refreshOwnerData, askConfirm, showNotice,
    revealEntry, setTab, openAccount:openConnectAccountDialog, openClientImport:text => openClientImport(ui, text),
    openLibrary:(initial) => openExtension(ui, initial), openDirectory:(kind, query) => openDirectory(ui, kind, query), ...setupDialog()
  };

  function renderAll() {
    renderTopbar();
    renderOverview();
    placeUnlockCard();
    renderAccounts();
    renderConnections(ui);
    renderAccess();
    renderInboxQuickGrants();
    renderApprovals();
  }

  function resolveInitialTab() {
    const hash = location.hash.replace(/^#/, '');
    if (['manage', 'approvals'].includes(hash)) return 'activity';
    if (Object.hasOwn(TAB_MAP, hash)) return hash;
    return isConsolePath ? 'inbox' : 'accounts';
  }

  clearClientSession(false);
  window.addEventListener('hashchange', () => setTab(resolveInitialTab(), false));
  setTab(resolveInitialTab(), false);
  renderAll();
})();
