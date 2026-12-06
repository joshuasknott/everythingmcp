'use strict';

const providers = {
  gmail: ['Gmail', 'red blue green yellow'],
  github: ['GitHub', 'ink'],
  outlook: ['Outlook', 'sky'],
  gcalendar: ['Google Calendar', 'indigo yellow'],
  slack: ['Slack', 'cyan pink yellow green'],
  gdrive: ['Google Drive', 'green yellow blue'],
  notion: ['Notion', 'ink grey'],
  dropbox: ['Dropbox', 'indigo'],
  linear: ['Linear', 'lavender'],
  figma: ['Figma', 'red lavender cyan green yellow']
};
const samples = {
  gmail: [['alex@acme.co','Work'], ['alex@gmail.com','Personal']],
  github: [['@acme-alex','Studio'], ['@alexchen','Personal']],
  outlook: [['alex@uni.edu','University'], ['alex@north.co','Consulting']],
  gcalendar: [['alex@acme.co','Work'], ['family@gmail.com','Family']],
  slack: [['acme-studio','Studio'], ['design-club','Community']],
  gdrive: [['alex@acme.co','Work'], ['archive@gmail.com','Archive']],
  notion: [['Acme workspace','Studio'], ['Alex’s workspace','Personal']],
  dropbox: [['alex@acme.co','Studio'], ['alex@gmail.com','Photos']],
  linear: [['acme-product','Product'], ['alex-labs','Side projects']],
  figma: [['alex@acme.co','Studio'], ['alex@north.co','Freelance']]
};
const supported = ['gmail', 'github', 'outlook', 'gcalendar', 'gdrive'];
const preview = location.pathname === '/preview';
const byId = id => document.getElementById(id);
const dialog = byId('dialog');
const form = byId('form');
const endpoint = location.origin + '/mcp';
let token = '';
let demo = false;
let accounts = preview ? Object.entries(samples).flatMap(([provider, entries]) =>
  entries.map(([identity, label]) => ({provider, identity, label}))) : [];

function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function render() {
  const directory = byId('directory');
  directory.replaceChildren();
  byId('mode').textContent = preview ? 'Preview · Example accounts' : demo ? 'Demo · Synthetic accounts' : '';
  for (const [key, [name, colours]] of Object.entries(providers)) {
    const entries = accounts.filter(a => a.provider === key);
    if (!entries.length) continue;
    const card = element('section', undefined, 'provider');
    const stripe = element('div', undefined, 'stripe');
    stripe.setAttribute('aria-hidden', 'true');
    for (const colour of colours.split(' ')) stripe.append(element('i', undefined, colour));
    const heading = element('h2');
    const logo = element('img', undefined, 'icon');
    logo.src = '/ui/icons/' + key + '.png';
    logo.alt = '';
    heading.append(logo, name);
    const list = element('ul', undefined, 'accounts');
    for (const account of entries) {
      const tile = element('li', undefined, 'account');
      tile.append(element('strong', account.identity), element('span', account.label));
      list.append(tile);
    }
    card.append(stripe, heading, list);
    directory.append(card);
  }
  if (!accounts.length) {
    const empty = element('section', undefined, 'empty');
    empty.append(element('h2', token ? 'Connect your first account' : 'Your connected accounts'));
    if (!token) {
      empty.append(element('p', 'Unlock your directory with your owner token.'));
      const unlock = element('button', 'Unlock accounts');
      unlock.onclick = () => unlockForm(false);
      empty.append(unlock);
    }
    directory.append(empty);
  }
}

function sheet(title) {
  byId('dialog-title').textContent = title;
  byId('message').textContent = '';
  form.replaceChildren();
  if (!dialog.open) dialog.showModal();
}

function field(labelText, control) {
  const label = element('label', labelText);
  label.append(control);
  form.append(label);
  control.required = true;
  return control;
}

function submitButton(text, action) {
  const button = element('button', text, 'primary');
  button.type = 'submit';
  form.append(button);
  form.onsubmit = async event => {
    event.preventDefault();
    button.disabled = true;
    try { await action(); }
    catch (error) { byId('message').textContent = error.message; }
    finally { button.disabled = false; }
  };
}

async function ownerCall(op, payload, credential = token) {
  const response = await fetch('/api/owner/' + op, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + credential},
    body: JSON.stringify(payload)
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error || 'Request failed.');
  return body;
}

function unlockForm(andConnect) {
  sheet('Unlock accounts');
  const secret = field('Owner token', element('input'));
  secret.type = 'password';
  secret.autocomplete = 'off';
  submitButton('Unlock', async () => {
    const credential = secret.value.trim();
    const entries = await ownerCall('accounts', {}, credential);
    const status = await ownerCall('status', {}, credential);
    if (!dialog.open || !secret.isConnected) return;
    secret.value = '';
    token = credential;
    accounts = entries;
    demo = status.demo;
    render();
    if (andConnect) connectForm();
    else dialog.close();
  });
  secret.focus();
}

function connectForm() {
  sheet(preview ? 'Connect an example account' : 'Connect an account');
  if (demo) {
    form.append(element('p', 'This broker is in demo mode. Start a live installation to connect provider accounts.'));
    return;
  }
  if (preview) form.append(element('p', 'Try the layout with an example identity. It stays on this page until you refresh.'));
  const select = field('Provider', element('select'));
  for (const key of preview ? Object.keys(providers) : supported) {
    select.add(new Option(providers[key][0], key));
  }
  const identity = preview ? field('Email, handle or workspace', element('input')) : null;
  const label = field('Account label', element('input'));
  label.placeholder = 'Work or personal';
  label.maxLength = 100;
  submitButton(preview ? 'Add example account' : 'Continue with provider', async () => {
    const name = label.value.trim();
    if (!name) throw Error('Enter an account label.');
    if (!preview) {
      const {url} = await ownerCall('oauth_start', {provider: select.value, label: name, write: false});
      if (dialog.open && select.isConnected) location.assign(url);
      return;
    }
    const value = identity.value.trim();
    if (!value) throw Error('Enter an example identity.');
    if (accounts.some(a => a.provider === select.value && a.identity === value)) throw Error('This account is already listed.');
    accounts.push({provider: select.value, label: name, identity: value});
    render();
    dialog.close();
  });
  select.focus();
}

byId('connect').onclick = () => preview || token ? connectForm() : unlockForm(true);
byId('close').onclick = () => dialog.close();
dialog.onclose = () => { form.replaceChildren(); form.onsubmit = null; };
byId('endpoint').textContent = endpoint;
let copyTimer;
byId('copy').onclick = async () => {
  const caption = byId('copy').querySelector('span');
  try {
    await navigator.clipboard.writeText(endpoint);
    caption.textContent = 'Copied';
  } catch {
    const range = document.createRange();
    range.selectNodeContents(byId('endpoint'));
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    caption.textContent = 'URL selected';
  }
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { caption.textContent = 'Copy'; }, 2200);
};
render();
