// This page reads public setup notes only. Search terms never leave the page.
const byId = id => document.getElementById(id);
const root = byId('finder');
const input = byId('find');
const kind = byId('kind');
const count = byId('find-count');
const results = byId('find-results');
const notes = byId('connection-notes');
const empty = byId('no-matches');
const pages = root.querySelector('.pages');
const previous = byId('prev-page');
const next = byId('next-page');
const narrow = matchMedia('(max-width: 48rem)');
const size = 6;
const featured = ['Gmail','Codex','Claude Code','Figma','Playwright','Google Sheets'];
const icons = {
  app:'M4 3h16a1 1 0 0 1 1 1v12H3V4a1 1 0 0 1 1-1ZM8 21h8m-4-5v5',
  account:'M3 5h18v14H3zM3 13h4l2 3h6l2-3h4',
  agent:'M12 2C11 9 9 11 2 12c7 1 9 3 10 10 1-7 3-9 10-10-7-1-9-3-10-10Z',
  recipe:'M5 7h14M5 17h14M9 4v6m6 4v6',
  tool:'M9 3 4 12l5 9m6-18 5 9-5 9'
};
const routes = {
  'add-harness':['Connect app','Connect your app'],
  hosted:['Separate HTTPS service','Check hosted client requirements'],
  connect:['Accounts → Add account','Link an account'],
  office:['Accounts → Add account','Set up office accounts'],
  sources:['Accounts → Add account','Check account scopes'],
  mapping:['Tools → Map to account','Map a tool to an account'],
  events:['Overview → Event inboxes','Set up an event inbox'],
  agents:['Agents → Add agent','Add an agent'],
  'remote-agents':['Agents → Add agent','Use a remote agent'],
  providers:['Agents → Add agent','Choose models and limits'],
  tools:['Tools → Add tool','Set up tools'],
  files:['Tools → Add from file','Review skills and extensions'],
  library:['Add connection','Open the connection guide'],
  builder:['Overview → Build a connector','Build an API connector'],
  transfer:['Overview → Transfer setup','Move your setup'],
  import:['Import from another app','Import existing connections']
};
let all = [];
let matches = [];
let offset = 0;
let current = null;
let entries = [];
const normal = term => term.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g,' ').trim();

function child(parent, tag, content) {
  const node = document.createElement(tag);
  if (content) node.textContent = content;
  parent.append(node);
  return node;
}

function mark(parent, item) {
  if (item.icon) {
    const image = child(parent, 'img');
    image.src = '/assets/' + item.icon + '.svg';
    image.alt = '';
    return;
  }
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const path = document.createElementNS(svg.namespaceURI,'path');
  svg.setAttribute('aria-hidden','true');
  svg.setAttribute('viewBox','0 0 24 24');
  path.setAttribute('d', icons[item.group]);
  svg.append(path);
  parent.append(svg);
}

function setup(item) {
  const [path, title] = routes[item.guide];
  if (item.group === 'recipe') {
    return ['Add connection → ' + item.name, title,
      'Check the provider instructions, destination and permissions. Review the available operations before sharing.'];
  }
  if (item.group === 'app') {
    return [path, title, 'Confirm the client and its return address. Choose a small grant first, then ask the app to list what it can use.'];
  }
  if (item.group === 'account') {
    return [path, title, 'Use a distinct account label. In App access, choose which apps can search this account and which can read its contents.'];
  }
  if (item.group === 'agent') {
    return [path, title, 'Choose a separate profile for each identity. Check access, usage limits and billing before delegating a task.'];
  }
  return [path, title, 'Review the settings on your own computer. Choose any app permissions separately in App access.'];
}

function describe(item) {
  const [path, guide, action] = setup(item);
  notes.replaceChildren();
  const header = child(notes, 'header');
  mark(header, item);
  const label = child(header, 'div');
  child(label, 'small', item.mode);
  child(label, 'h3', item.name).id = 'entry-name';
  child(notes,'p',item.note);
  child(notes,'strong',path);
  child(notes,'p',action);
  const link = child(notes,'a',guide);
  link.href = '/docs/#' + item.guide;
}

function show(item) {
  current = item;
  notes.hidden = !item;
  if (item) describe(item);
  else notes.replaceChildren();
  if (!narrow.matches || !item) root.querySelector('.lookup-body').append(notes);
  for (const [button, entry] of entries) {
    const selected = entry === item;
    button.removeAttribute(narrow.matches ? 'aria-pressed' : 'aria-expanded');
    button.setAttribute(narrow.matches ? 'aria-expanded' : 'aria-pressed', String(selected));
    if (selected && narrow.matches) button.after(notes);
  }
}

function render() {
  const shown = matches.slice(offset, offset + size);
  const range = matches.length > size ? (offset + 1) + '–' + (offset + shown.length) + ' of ' : '';
  count.textContent = matches.length ? range + matches.length +
    (matches.length === 1 ? ' setup option' : ' setup options') : 'No matching connections';
  previous.disabled = offset === 0;
  next.disabled = offset + size >= matches.length;
  pages.hidden = matches.length <= size;
  byId('find-page').textContent = 'Page ' + (offset / size + 1) + ' of ' + Math.ceil(matches.length / size);
  empty.hidden = Boolean(matches.length);
  results.replaceChildren();
  entries = shown.map(item => {
    const button = child(results, 'button');
    button.type = 'button';
    button.setAttribute('aria-controls',notes.id);
    mark(button, item);
    child(button,'span',item.name);
    child(button,'small',item.mode);
    button.addEventListener('click',() => {
      show(narrow.matches && current === item ? null : item);
      if (narrow.matches && current) {
        // If an earlier item closed above the new one, keep the selection in view.
        const area = notes.getBoundingClientRect();
        if (button.getBoundingClientRect().top < 0 || area.bottom > innerHeight) {
          button.scrollIntoView({block:'start'});
        }
      }
    });
    return [button,item];
  });
  show(narrow.matches ? null : shown[0] || null);
}

function filter() {
  const query = normal(input.value);
  const unsupported = !query && input.value.trim();
  const words = query.split(' ');
  const rank = item => {
    if (query) {
      if (normal(item.name) === query) return -2;
      return normal(item.name).startsWith(query) ? -1 : 0;
    }
    const order = featured.indexOf(item.name);
    return order === -1 || (item.group === 'app' && item.name === 'Claude Code') ||
      (item.group === 'agent' && item.name === 'Codex') ? featured.length : order;
  };
  const inGroup = item => {
    if (!kind.value || kind.value === item.group) return true;
    if (item.group !== 'recipe') return false;
    // A setup recipe is also discoverable by the connection it produces.
    return kind.value === (item.mode === 'Account setup' ? 'account' : 'tool');
  };
  matches = all.filter(item => !unsupported && inGroup(item) &&
    words.every(word => item.search.includes(word) || item.flat.includes(word)));
  matches.sort((a,b) => rank(a) - rank(b) || a.name.localeCompare(b.name,'en'));
  offset = 0;
  render();
}

function move(step) {
  offset += step * size;
  render();
  entries[0]?.[0].focus({preventScroll:true});
  results.scrollIntoView({block:'nearest'});
}

const recovery = byId('finder-recovery');
const retry = byId('retry-finder');

async function loadDirectory() {
  // Only retry a dropped public file transfer. No query or account data is sent.
  for (let attempt = 0; attempt < 2; ++attempt) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8500);
    try {
      const response = await fetch('/connections.json', {
        credentials:'omit', signal:controller.signal, cache:attempt ? 'reload' : 'default'
      });
      if (!response.ok) throw new Error('Directory unavailable');
      const entries = await response.json();
      if (!Array.isArray(entries) || !entries.length) throw new Error('Empty directory');
      return entries;
    } catch (error) {
      if (attempt || !['AbortError','TypeError'].includes(error.name)) throw error;
    } finally {
      clearTimeout(timer);
    }
  }
}

async function start() {
  all = (await loadDirectory()).map(item => {
    const search = normal([item.name,item.mode,item.keywords,item.group].join(' '));
    return {...item, search, flat:search.replaceAll(' ','')};
  });
  filter();
  root.hidden = false;
  document.querySelector('.uses').hidden = true;
  input.addEventListener('input',filter);
  kind.addEventListener('change',filter);
  previous.addEventListener('click',() => move(-1));
  next.addEventListener('click',() => move(1));
  byId('find-reset').addEventListener('click',() => {
    input.value = kind.value = '';
    filter();
    input.focus();
  });
  narrow.addEventListener('change',() => show(current || (narrow.matches ? null : matches[offset])));
}

async function openDirectory(requested) {
  retry.disabled = true;
  if (requested) retry.textContent = 'Loading…';
  try {
    await start();
    recovery.hidden = true;
    if (requested) input.focus();
  } catch {
    root.hidden = true;
    document.querySelector('.uses').hidden = false;
    recovery.hidden = false;
  } finally {
    retry.textContent = 'Retry search';
    retry.disabled = false;
  }
}

retry.addEventListener('click', () => openDirectory(true));
openDirectory(false);
