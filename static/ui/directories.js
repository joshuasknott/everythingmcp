import {el, formField, setBusy} from './dom.js';
import {connectionForm} from './connection-forms.js';

function button(label, action, primary = false) {
  const control = el('button', label, primary ? 'btn btn-primary' : 'btn btn-secondary btn-sm');
  control.type = 'button';
  control.addEventListener('click', action);
  return control;
}

function facts(pairs) {
  const list = el('dl', undefined, 'proposal-meta');
  for (const [key, value] of pairs) {
    if (value) list.append(el('dt', key), el('dd', value));
  }
  return list;
}

function optionNotes(option) {
  const nodes = [];
  if (option.url) {
    nodes.push(el('p', 'This server receives tool requests and any credentials you choose to share. Verify its domain independently.', 'alert-warning'));
    if (option.headers) nodes.push(el('p', 'No headers were imported. Supply a dedicated token or review OAuth if needed.', 'field-hint'));
  } else {
    nodes.push(el('p', 'The first launch can download and run code with your local permissions. The main package version is pinned. Its dependencies and updates may vary.', 'alert-warning'));
    if (option.variables.length) {
      nodes.push(el('p', 'No environment values were imported. Review these settings with the publisher before launch.', 'field-hint'),
        el('pre', option.variables.join('\n'), 'proposal-body'));
    }
  }
  return nodes;
}

export function openDirectory(ui, kind, query = '') {
  const acp = kind === 'acp';
  const title = acp ? 'ACP Registry' : 'MCP Registry';
  const root = el('div', undefined, 'stack');
  const form = el('form', undefined, 'stack settings-form');
  const search = el('input');
  Object.assign(search, {type:'search', spellcheck:false, autocomplete:'off', maxLength:96,
    value:String(query).slice(0, 96), placeholder:acp ? 'e.g. Codex' : 'e.g. filesystem'});
  const submit = el('button', 'Search registry', 'btn btn-primary');
  submit.type = 'submit';
  const field = formField(acp ? 'Agent name' : 'Server name', search, acp
    ? 'Search fetches public entries from cdn.agentclientprotocol.com. Your filter stays here.'
    : 'Search sends this public name to registry.modelcontextprotocol.io. Keep private data and keys out of this field.');
  form.append(field, submit);
  const status = el('p', '', 'field-hint');
  status.setAttribute('role', 'status');
  status.hidden = true;
  const results = el('div', undefined, 'stack');
  const footer = el('div', undefined, 'row-wrap');
  const warning = el('p', 'Listings come from publishers. Check the name, source and permissions before connecting. Search and review are read-only.', 'alert-info');
  root.append(form, warning, status, results, footer);
  let busy = false;
  let lastQuery;
  const seen = new Set();

  function draft(entry, option) {
    if (!root.isConnected || busy) return;
    const initial = {label:entry.title, fromDirectory:true};
    if (option.url) Object.assign(initial, {url:option.url, publicOnly:true});
    else Object.assign(initial, {command:option.command, args:option.args});
    const fields = connectionForm(ui, acp ? 'agent' : 'source',
      acp ? 'acp' : option.url ? 'http' : 'stdio', initial);
    const intro = el('div', undefined, 'stack');
    const head = el('div', undefined, 'row-between');
    const back = button('Back to results', () => {
      ui.showSetup(title, root);
      results.querySelector('details[open] summary')?.focus();
    });
    head.append(el('strong', title + ' · ' + entry.version), back);
    intro.append(head, facts([['Listing', entry.id], ['Publisher', entry.publisher], ['Package', option.url ? '' : option.label]]),
      ...optionNotes(option));
    fields.prepend(intro);
    ui.showSetup(acp ? 'Review ACP agent' : 'Review MCP server', fields);
  }

  function render(entry) {
    const item = el('details', undefined, 'accordion-details');
    const summary = el('summary', entry.title + ' · ' + entry.version);
    const body = el('div', undefined, 'stack');
    body.append(facts([['Listing', entry.id], ['Publisher', entry.publisher], ['Source', entry.repository]]));
    if (entry.summary) body.append(el('p', entry.summary, 'field-hint'));
    for (const option of entry.options) {
      if (option.blocked) {
        body.append(el('p', option.blocked, 'field-hint'));
        continue;
      }
      body.append(el('strong', option.label));
      if (option.url) body.append(facts([['Endpoint', option.url]]));
      else body.append(facts([['Executable', option.command]]),
        el('pre', JSON.stringify(option.args, null, 2), 'proposal-body'));
      body.append(...optionNotes(option),
        button(option.url ? 'Review server' : 'Review package', () => draft(entry, option)));
    }
    item.append(summary, body);
    results.append(item);
  }

  async function load(cursor = '') {
    if (busy) return;
    if (!cursor) {
      lastQuery = search.value.trim();
      results.replaceChildren();
      seen.clear();
    }
    footer.replaceChildren();
    busy = true;
    search.disabled = true;
    const done = setBusy(submit, true, 'Searching…');
    status.hidden = true;
    try {
      const reply = await ui.ownerCall('search_directory', {kind, query:lastQuery, cursor, confirm:true});
      if (!root.isConnected) return;
      seen.add(cursor);
      for (const entry of reply.items) {
        if (!seen.has('item:' + entry.id)) render(entry);
        seen.add('item:' + entry.id);
      }
      const count = results.childElementCount;
      status.textContent = count ? count + (count === 1 ? ' listing' : ' listings') +
        '. Expand one to inspect the publisher and setup.' : 'No matching entries here. Try a shorter name.';
      status.className = 'field-hint';
      if (reply.more && !seen.has(reply.more) && count < 100) {
        footer.append(button('Show more', () => load(reply.more)));
      } else if (reply.more || reply.truncated) {
        footer.append(el('p', 'Refine the search to see more results.', 'field-hint'));
      }
    } catch (error) {
      if (!root.isConnected) return;
      status.className = 'alert-error';
      status.textContent = error.message || 'Could not contact the registry. Try again.';
      if (cursor) footer.append(button('Try again', () => load(cursor)));
    } finally {
      status.hidden = false;
      search.disabled = false;
      done();
      busy = false;
    }
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    load();
  });
  search.addEventListener('input', () => {
    if (search.value.trim() !== lastQuery) {
      results.replaceChildren();
      footer.replaceChildren();
      status.hidden = true;
    }
  });
  ui.showSetup(title, root);
}
