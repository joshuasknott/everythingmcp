import {el, formField, glyph, setBusy} from './dom.js';
import {connectionForm} from './connection-forms.js';

const kinds = {http:'HTTP server', stdio:'Local MCP server', skill:'Skill', bundle:'Desktop extension',
  agent:'ACP agent', unknown:'Unsupported entry'};

function button(title, primary, callback) {
  const control = el('button', title, 'btn ' + (primary ? 'btn-primary' : 'btn-secondary'));
  control.type = 'button';
  control.addEventListener('click', callback);
  return control;
}

// Only a chosen entry can open a form. Form submission goes through the usual
// connection review and owner checks. Neither scan nor selection installs it.
export function openClientImport(ui, text = '') {
  const root = el('div', undefined, 'stack client-import');
  const status = el('p', undefined, 'field-hint');
  status.setAttribute('role', 'status');
  const local = el('div', undefined, 'stack');
  const manual = el('details', undefined, 'accordion-details');
  const input = el('textarea');
  Object.assign(input, {rows:5, spellcheck:false, autocomplete:'off', maxLength:250000,
    placeholder:'{"mcpServers":{"example":{"url":"https://example.org/mcp"}}}'});
  const file = el('input');
  Object.assign(file, {type:'file', accept:'.json,.jsonc,.toml'});
  const results = el('div', undefined, 'stack import-results');
  const controls = el('div', undefined, 'row-wrap');
  const title = 'Import from another app';
  let busy = false;

  function feedback(text, failed = false) {
    status.textContent = text;
    status.className = failed ? 'alert-error' : 'field-hint';
    status.hidden = !text;
    if (failed) status.scrollIntoView({block:'nearest'});
  }
  function transfer(action, other = {}) {
    return ui.ownerCall('client_transfer', {confirm:true, action, ...other});
  }

  async function process(control, pending, action) {
    if (busy) return;
    busy = true;
    const done = setBusy(control, true, pending);
    feedback('');
    try {
      await action();
    } catch (error) {
      if (root.isConnected) feedback(error.message || 'Could not read this entry. Check the file and try again.', true);
    } finally {
      busy = false;
      done();
    }
  }

  function review(entry, control) {
    return process(control, 'Opening…', async () => {
      const external = ['bundle','skill'].includes(entry.kind);
      if (external && !await ui.askConfirm({
        title:'Open this ' + kinds[entry.kind].toLowerCase() + ' for review?',
        bodyNodes:[el('p', 'Show the path of the selected file from ' + entry.source +
          ' and continue to the library. You can inspect it before deciding whether to add it.')],
        confirmText:'Review file'
      })) return;
      if (!root.isConnected) return;
      const draft = await transfer('review', {id:entry.id});
      if (!root.isConnected) return;
      if (external) {
        ui.openLibrary({kind:draft.kind, path:draft.path});
        return;
      }
      const agent = draft.kind === 'agent';
      const form = connectionForm(ui, agent ? 'agent' : 'source', agent ? draft.preset : draft.kind, draft.initial);
      const origin = el('div', undefined, 'stack import-review');
      const back = button('Back to results', false, () => ui.showSetup(title, root));
      back.classList.add('btn-sm');
      const head = el('div', undefined, 'row-between');
      head.append(el('strong', entry.source + ' · ' + entry.name), back);
      origin.append(head, el('p', 'Only this draft has changed. Check every field and choose a new connection name.', 'field-hint'));
      if (draft.omitted.length) {
        origin.append(el('p', 'Left out for your review — ' + draft.omitted.join(', ') +
          '. Supply any settings you still need. Keep secrets out of arguments and URLs.', 'alert-warning'));
      }
      form.prepend(origin);
      ui.showSetup(agent ? 'Review an installed agent' : 'Review an MCP server', form);
    });
  }

  function show(result) {
    results.replaceChildren();
    const count = result.entries.length;
    let message = count ? count + (count === 1 ? ' entry found.' : ' entries found.') +
      ' Choose one to review. Names may be hidden for privacy.'
      : 'No matching entries found. Try pasting a server configuration below.';
    if (result.skipped) message += ' ' + result.skipped + ' unreadable or unsupported settings files skipped.';
    if (result.truncated) message += ' Results limited. Paste a smaller selection to see other entries.';
    feedback(message);
    if (!count) return;
    const filter = el('input');
    Object.assign(filter, {type:'search', autocomplete:'off', placeholder:'Filter by app or type'});
    filter.setAttribute('aria-label','Filter imported connections');
    const list = el('div', undefined, 'import-list');
    const empty = el('p', 'No matches. Clear the filter to see all entries.', 'field-hint');
    empty.hidden = true;
    for (const entry of result.entries) {
      const row = el('div', undefined, 'import-row');
      const icon = glyph(({agent:'agents', skill:'tools', bundle:'plug'})[entry.kind] || 'server');
      const info = el('div');
      const note = [kinds[entry.kind], entry.source];
      if (entry.disabled) note.push('disabled in source');
      if (entry.private) note.push('private settings omitted');
      info.append(el('strong', entry.name), el('p', note.join(' · '), 'field-hint'));
      if (entry.issue) info.append(el('p', entry.issue, 'field-hint'));
      const choose = button('Review', false, () => review(entry, choose));
      choose.classList.add('btn-sm');
      choose.setAttribute('aria-label', 'Review ' + entry.name + ' from ' + entry.source);
      choose.disabled = Boolean(entry.issue);
      row.append(icon, info, choose);
      list.append(row);
    }
    filter.addEventListener('input', () => {
      const query = filter.value.trim().toLowerCase();
      for (const row of list.children) row.hidden = !row.textContent.toLowerCase().includes(query);
      empty.hidden = Boolean(list.querySelector(':not([hidden]).import-row'));
    });
    results.append(filter, empty, list);
    filter.focus({preventScroll:true});
    results.scrollIntoView({block:'nearest'});
  }

  const scan = button('Find local connections', true, () => process(scan, 'Checking…', async () => {
    const result = await transfer('scan');
    if (root.isConnected) show(result);
  }));
  const paste = button('Check configuration', false, () => process(paste, 'Checking…', async () => {
    const selected = file.files[0];
    if (selected?.size > 250000) throw new Error('Use a configuration up to 250 KB.');
    const content = selected ? await selected.text() : input.value;
    if (!content.trim()) throw new Error('Paste a configuration or choose a file.');
    if (!root.isConnected) return;
    input.value = '';
    file.value = '';
    const result = await transfer('paste', {content});
    if (!root.isConnected) return;
    manual.open = false;
    show(result);
  }));
  file.addEventListener('change', () => { if (file.files.length) input.value = ''; });
  input.addEventListener('input', () => { file.value = ''; });
  const fields = el('div', undefined, 'stack');
  fields.append(formField('Configuration file', file), formField('Or paste JSON, JSONC or TOML', input),
    el('p', 'Remove secrets before pasting. The selected configuration goes only to your local Hitch service. The input clears after submission.', 'field-hint'), paste);
  manual.append(el('summary', 'Choose a file or paste a configuration'), fields);
  controls.append(scan);
  local.append(el('p', 'Check user settings for supported MCP apps, installed agents, skill folders and .mcpb files in Downloads.'),
    el('p', 'Hitch leaves your originals alone. This check runs no programs and makes no requests to providers. Sign-ins, permissions and environment values stay behind.', 'field-hint'),
    controls);
  feedback('');
  if (typeof text === 'string' && text) {
    input.value = text;
    manual.open = true;
  }
  root.append(local, manual, status, results);
  ui.showSetup(title, root);
}
