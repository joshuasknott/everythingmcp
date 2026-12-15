import {el, formField, glyph, setBusy} from './dom.js';
import {connectionForm} from './connection-forms.js';

if (typeof document !== 'undefined') {
  const style = el('link');
  style.rel = 'stylesheet';
  style.href = '/ui/portable.css';
  document.head.append(style);
}

const roles = {agent:'Agent', source:'Tool source', application:'Sign-in app', account:'Account'};
const symbols = {agent:'agents', source:'tools', application:'lock', account:'accounts'};

function button(text, run, primary = false) {
  const node = el('button', text, 'btn ' + (primary ? 'btn-primary' : 'btn-secondary'));
  node.type = 'button';
  node.addEventListener('click', run);
  return node;
}

function field(type, value = '', required = true) {
  const node = el('input');
  Object.assign(node, {type, value, required, autocomplete:type === 'password' ? 'new-password' : 'off',
    autocapitalize:'off', spellcheck:false, maxLength:4096});
  return node;
}

function check(title, checked = false) {
  const node = el('label', undefined, 'portable-check');
  const input = field('checkbox', '', false);
  input.checked = checked;
  node.append(input, el('span', title));
  return {node, input};
}

function metadata(item) {
  const block = el('div', undefined, 'portable-name');
  const names = {gdocs:'Google Docs', gdrive:'Google Drive', gmail:'Gmail', github:'GitHub',
    openai:'OpenAI', anthropic:'Anthropic', acp:'ACP', local_chat:'Local model', docker_acp:'Offline ACP',
    http:'MCP over HTTP', stdio:'MCP over stdio', local:'Local command', skill:'Skill', bundle:'Desktop extension'};
  const kind = Object.hasOwn(names, item.kind) ? names[item.kind] : item.kind;
  block.append(el('strong', item.label), el('small', roles[item.role] + ' · ' + kind, 'field-hint'));
  return block;
}

function choices(entries, mount) {
  const header = el('div', undefined, 'row-between');
  const all = check('All settings');
  const count = el('span', '', 'field-hint');
  count.setAttribute('role','status');
  header.append(all.node, count);
  const list = el('div', undefined, 'portable-entries');
  const controls = entries.map(entry => {
    const row = el('div', undefined, 'portable-choice');
    const select = check('');
    select.input.setAttribute('aria-label', 'Select ' + entry.label + ' · ' + entry.kind);
    select.node.lastChild.replaceWith(metadata(entry));
    row.append(select.node);
    const extra = {};
    for (const [key, title] of [['credentials', 'Include credentials'], ['launch', 'Include launch settings']]) {
      if (!entry[key]) continue;
      const option = check(title);
      option.input.setAttribute('aria-label', title + ' for ' + entry.label);
      option.node.classList.add('portable-sensitive');
      extra[key] = option.input;
      row.append(option.node);
    }
    list.append(row);
    return {id:entry.id, selected:select.input, extra};
  });
  function update() {
    const n = controls.filter(row => row.selected.checked).length;
    count.textContent = n + ' of ' + controls.length + ' selected';
    all.input.checked = n === controls.length;
    all.input.indeterminate = n > 0 && n < controls.length;
    for (const row of controls) for (const option of Object.values(row.extra)) {
      option.disabled = !row.selected.checked;
      if (option.disabled) option.checked = false;
    }
  }
  all.input.addEventListener('change', () => {
    for (const row of controls) row.selected.checked = all.input.checked;
    update();
  });
  list.addEventListener('change', update);
  update();
  mount.append(header, list);
  return () => {
    const selected = controls.filter(row => row.selected.checked).map(row => ({
      id:row.id, credentials:!!row.extra.credentials?.checked, launch:!!row.extra.launch?.checked
    }));
    if (!selected.length) throw new Error('Choose at least one entry.');
    return selected;
  };
}

function reviewSummary(selected) {
  const n = selected.length;
  const privateCount = selected.filter(item => item.credentials).length;
  const launchCount = selected.filter(item => item.launch).length;
  const notes = [el('p', n + (n === 1 ? ' selected entry' : ' selected entries') + '. No grants, task history or provider sessions transfer.')];
  if (privateCount || launchCount) notes.push(el('p', privateCount + ' with credentials · ' + launchCount +
    ' with local launch settings. Anyone with the file and passphrase can read its contents.', 'alert-warning'));
  return notes;
}

function download(content) {
  const url = URL.createObjectURL(new Blob([content], {type:'application/octet-stream'}));
  const link = el('a');
  link.href = url;
  link.download = 'Hitch-setup-' + new Date().toISOString().slice(0,10) + '.hitch';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function description(item) {
  const notes = el('div', undefined, 'stack');
  const table = el('dl', undefined, 'proposal-meta');
  const fact = (key, value) => table.append(el('dt', key), el('dd', String(value)));
  fact('Connection', item.label);
  fact(roles[item.role], item.kind);
  fact('Credentials', item.credentials ? 'Included · hidden' : 'None imported');
  if (item.policy) {
    const p = item.policy;
    const usd = value => value == null ? 'None' : '$' + value;
    fact('Monthly tasks', p.monthly_tasks ?? 'Unlimited');
    if ('provider_usd' in p) {
      fact('Profile limit', usd(p.monthly_usd));
      fact('Provider limit', usd(p.provider_usd));
      fact('Input / output per million', usd(p.input_rate) + ' / ' + usd(p.output_rate));
    }
    if (p.route) fact('Routing', p.route + ' · ' + p.tier);
    fact('Used in ' + item.usage.month, item.usage.tasks + ' tasks · $' + item.usage.usd +
      ' profile · $' + item.usage.provider + ' provider');
  }
  notes.append(table);
  if (Object.keys(item.settings).length) {
    notes.append(el('pre', JSON.stringify(item.settings, null, 2), 'portable-settings'));
  }
  if (item.policy) notes.append(el('p',
    'Current-month usage counts toward the limits. A stricter provider cap stays in force. Spending after export is tracked separately on each installation.',
    'field-hint'));
  return notes;
}

function editSource(ui, item) {
  if (['skill','bundle'].includes(item.kind)) {
    ui.openLibrary({kind:item.kind, path:'', digest:item.settings.digest, label:item.label});
    return;
  }
  const fields = item.settings;
  const form = connectionForm(ui, 'source', item.kind, {...fields, label:item.label});
  const fill = (key, value) => {
    const input = form.querySelector('[aria-label="' + key + '"]');
    if (input && value) {
      input.value = value;
      const parent = input.closest('details');
      if (parent) parent.open = true;
    }
  };
  fill('Working folder', fields.cwd);
  if (item.kind === 'local') {
    fill('Tool name', fields.name);
    fill('Description', fields.description);
    fill('Input schema', JSON.stringify(fields.input_schema, null, 2));
  }
  form.prepend(el('p', 'Verify paths and addresses on this computer. Supply credentials separately and review the exact command or URL before connecting.', 'field-hint'));
  ui.showSetup('Review imported tool source', form);
}

function restoreFields(entry, content) {
  const label = field('text', entry.label);
  label.maxLength = entry.role === 'account' ? 100 : 80;
  content.append(formField('New connection name', label, 'Choose an unused name. Existing connections stay unchanged.'));
  const inputs = {};
  const add = (key, title, type = 'password', required = true, hint = '') => {
    const value = entry.settings[key] || '';
    const input = type === 'textarea' ? el('textarea') : field(type, value, required);
    if (type === 'textarea') Object.assign(input, {rows:3, autocomplete:'off', spellcheck:false,
      value:Array.isArray(value) ? value.join('\n') : value});
    inputs[key] = input;
    content.append(formField(title, input, hint));
  };
  if (entry.role === 'application' && !entry.credentials) {
    add('client_id', 'Client ID');
    add('client_secret', 'Client secret');
  }
  if (entry.role === 'agent') {
    if (['acp','docker_acp'].includes(entry.kind)) {
      add('command', 'Local executable', 'text', true, 'Use an absolute path to a trusted program on this computer.');
      if (entry.kind === 'acp') {
        add('args', 'Arguments', 'textarea', false, 'One argument per line. Leave credentials out.');
        add('cwd', 'Working folder', 'text', false);
        add('home', 'Profile home', 'text', false, 'Review the login in this folder. Environment values were not transferred.');
        add('env', 'Environment variables', 'password', false, 'Optional JSON object with only the variables this profile needs.');
      }
      content.append(el('p', 'A program runs with your user permissions. Check every path and argument before sharing it.', 'alert-warning'));
    } else if (!entry.credentials) {
      const optional = ['local_chat','ollama','lm_studio','vllm','a2a'].includes(entry.kind);
      add('api_key', entry.kind === 'vertex' ? 'Fresh access token' : 'Provider API key', 'password', !optional,
        (optional ? 'Optional. ' : '') + 'Only provide a key if you trust the provider and destination above.');
    }
  }
  return () => {
    if (![label, ...Object.values(inputs)].every(input => input.reportValidity())) return;
    const provided = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value]));
    if ('args' in provided) provided.args = provided.args.split('\n').filter(Boolean);
    if ('env' in provided) {
      try {
        provided.env = JSON.parse(provided.env || '{}');
        if (!provided.env || Array.isArray(provided.env) || typeof provided.env !== 'object') throw new Error();
      } catch { throw new Error('Enter one JSON object for the profile environment.'); }
    }
    return {label:label.value.trim(), provided};
  };
}

export function openPortable(ui) {
  const root = el('div', undefined, 'stack portable');
  const section = el('div', undefined, 'stack');
  const status = el('p', '', 'alert-error');
  status.hidden = true;
  status.setAttribute('role','alert');
  const nav = el('div', undefined, 'portable-nav');
  nav.setAttribute('role','group');
  nav.setAttribute('aria-label','Setup transfer');
  root.append(nav, section, status);
  const dialog = ui.showSetup('Transfer setup', root);
  let inventory = {available:[], staged:[]};
  let preview;
  let busy = false;
  const call = (action, data = {}) => ui.ownerCall('portable', {action, confirm:true, ...data});
  function forget() {
    if (preview) call('discard',{review:preview}).catch(() => {});
    preview = undefined;
  }
  dialog.addEventListener('close', forget, {once:true});

  async function active(btn, label, fn) {
    if (busy) return;
    busy = true;
    status.hidden = true;
    const done = setBusy(btn, true, label);
    nav.inert = true;
    try {
      await fn();
    } catch (error) {
      if (!root.isConnected) return;
      status.textContent = error.message || 'Check the settings and try again.';
      status.hidden = false;
      status.scrollIntoView({block:'nearest'});
    } finally {
      nav.inert = false;
      busy = false;
      done();
    }
  }

  function showExport() {
    section.append(el('p', 'Choose what to save in an encrypted file.'),
      el('p','Access grants, messages, task history, sign-in sessions and environment values stay here.', 'field-hint'));
    if (!inventory.available.length) {
      section.append(el('p', 'No connections to export yet. Choose Import to open a setup file.', 'alert-info'));
      return;
    }
    const selected = choices(inventory.available, section);
    const password = field('password');
    const again = field('password');
    password.maxLength = again.maxLength = 256;
    const save = button('Export encrypted file', () => active(save, 'Preparing…', async () => {
      const chosen = selected();
      if (!password.reportValidity() || !again.reportValidity()) return;
      if (password.value !== again.value) throw new Error('The passphrases do not match. Enter them again.');
      if (!await ui.askConfirm({title:'Save an encrypted copy?', bodyNodes:[
        ...reviewSummary(chosen), el('p','Keep the passphrase separately. Hitch cannot recover a forgotten passphrase.', 'field-hint')
      ], confirmText:'Save encrypted file'}) || !root.isConnected) return;
      const passphrase = password.value;
      password.value = again.value = '';
      const result = await call('export', {selected:chosen, passphrase});
      if (!root.isConnected) return;
      download(result.content);
      ui.showNotice('Encrypted setup file prepared. Keep the passphrase separately.', 'success');
      ui.closeSetup();
    }), true);
    section.append(formField('New transfer passphrase', password, 'Use 16–256 characters with at least eight different characters.'),
      formField('Repeat passphrase', again), save);
  }

  function showImport() {
    const file = field('file');
    file.accept = '.hitch,application/octet-stream';
    const password = field('password');
    password.maxLength = 256;
    const open = button('Review encrypted file', () => active(open, 'Opening…', async () => {
      if (!file.reportValidity() || !password.reportValidity()) return;
      const selected = file.files[0];
      if (selected.size > 900000) throw new Error('Choose an encrypted Hitch setup up to 900 KB.');
      const content = await selected.text();
      if (!root.isConnected) return;
      const passphrase = password.value;
      password.value = '';
      const result = await call('preview', {content, passphrase});
      file.value = '';
      preview = result.review;
      if (!root.isConnected) return forget();
      section.replaceChildren(el('p', 'Select settings to save for review. Nothing runs or gets shared when you import.'),
        el('p', 'Include credentials only from a file you trust. Leave them unchecked to sign in again.', 'field-hint'));
      const choose = choices(result.entries, section);
      const stage = button('Import selected settings', () => active(stage, 'Importing…', async () => {
        const selected = choose();
        if (!await ui.askConfirm({title:'Save these settings for review?', bodyNodes:[
          ...reviewSummary(selected), el('p','These entries stay encrypted and inactive until you finish setup for each one.')
        ], confirmText:'Import settings'}) || !root.isConnected) return;
        await call('stage', {review:preview, selected});
        preview = undefined;
        await refresh('staged');
      }), true);
      section.append(stage, button('Choose a different file', () => draw('import')));
    }), true);
    section.append(el('p', 'Open a .hitch setup file on this computer. You’ll see its entries before saving anything.'),
      formField('Encrypted setup file', file, 'Use a file up to 900 KB from a trusted source.'),
      formField('Transfer passphrase', password), open);
  }

  function inspect(entry) {
    section.replaceChildren(button('Back to imported settings', () => draw('staged')), description(entry));
    if (entry.role === 'source') {
      const extension = ['skill','bundle'].includes(entry.kind);
      section.append(el('p', extension ? 'Select the original file on this computer and compare its SHA-256 digest before installation.'
        : 'Review this source in tool setup. Sign-ins and environment variables stay on the original installation.', 'field-hint'),
        button(extension ? 'Choose local file' : 'Continue to tool setup', () => editSource(ui, entry), true));
    } else if (entry.role === 'account' && !entry.credentials) {
      section.append(el('p', 'Use the original account when you sign in. Add its named sign-in application first if needed.', 'field-hint'),
        button('Continue to account setup', () => {
          ui.closeSetup();
          ui.openAccount({provider:entry.kind, label:entry.label, settings:entry.settings.fields || {},
            applicationLabel:entry.settings.applicationLabel});
        }, true));
    } else {
      const read = restoreFields(entry, section);
      const restore = button('Review setup', () => active(restore, 'Reviewing…', async () => {
        const values = read();
        if (!values) return;
        const body = [description({...entry, label:values.label})];
        if (values.provided.command) {
          const {env, ...launch} = values.provided;
          body.push(el('strong','Launch settings on this computer'),
            el('pre',JSON.stringify({...launch, variables:Object.keys(env || {})}, null, 2), 'portable-settings'));
        }
        const account = entry.role === 'account';
        body.push(el('p', account
          ? 'Hitch will contact this provider with the saved credential to verify the account. Only search and read are enabled.'
          : 'Save this connection privately. No software starts, and no app gains access.', account ? 'alert-warning' : 'field-hint'));
        if (!await ui.askConfirm({title:account ? 'Verify and add this account?' : 'Save this connection?',
          bodyNodes:body, confirmText:account ? 'Verify account' : 'Save privately'}) || !root.isConnected) return;
        for (const input of section.querySelectorAll('input[type=password]')) input.value = '';
        await call('restore', {id:entry.id, ...values});
        await ui.refreshOwnerData();
        if (root.isConnected) {
          await refresh('staged');
          ui.showNotice(values.label + ' saved privately. Review access separately.', 'success');
        }
      }), true);
      section.append(restore);
    }
    section.firstChild.focus();
    section.firstChild.scrollIntoView({block:'nearest'});
  }

  function showStaged() {
    section.append(el('p', 'Imported settings stay encrypted and inactive until you finish each setup.'));
    if (!inventory.staged.length) {
      section.append(el('p','No entries awaiting review.', 'alert-info'));
      return;
    }
    section.append(el('p', 'Finish named sign-in applications before their accounts. Remove any setup copies you no longer need.', 'field-hint'));
    for (const item of inventory.staged) {
      const row = el('div', undefined, 'portable-row');
      const group = el('div', undefined, 'row-wrap');
      const review = button('Review', () => active(review,'Opening…', async () => {
        const result = await call('inspect', {id:item.id});
        if (root.isConnected) inspect(result);
      }));
      const remove = button('Remove', () => active(remove, 'Removing…', async () => {
        if (!await ui.askConfirm({title:'Remove imported settings?', danger:true, confirmText:'Remove settings',
          bodyNodes:[el('p','Remove the inactive copy of ' + item.label + '. Existing accounts and grants stay unchanged.')]}) ||
          !root.isConnected) return;
        await call('remove', {id:item.id});
        await refresh('staged');
      }));
      for (const control of [review, remove]) {
        control.classList.add('btn-sm');
        control.setAttribute('aria-label', control.textContent + ' ' + item.label);
      }
      group.append(review, remove);
      row.append(glyph(symbols[item.role]), metadata(item), group);
      section.append(row);
    }
  }

  function draw(tab) {
    if (!root.isConnected) return;
    forget();
    nav.replaceChildren();
    section.replaceChildren();
    status.hidden = true;
    for (const [id, name] of [['export','Export'], ['import','Import'], ['staged','Saved · ' + inventory.staged.length]]) {
      const option = button(name, () => draw(id), id === tab);
      option.setAttribute('aria-pressed', String(id === tab));
      nav.append(option);
    }
    ({export:showExport, import:showImport, staged:showStaged})[tab]();
    section.closest('#setup-body').scrollTop = 0;
  }

  async function refresh(tab) {
    inventory = await call('inventory');
    draw(tab || (inventory.staged.length ? 'staged' : inventory.available.length ? 'export' : 'import'));
  }
  const retry = button('Retry', () => active(retry, 'Reading…', () => refresh()));
  section.append(retry);
  active(retry, 'Reading…', () => refresh());
}
