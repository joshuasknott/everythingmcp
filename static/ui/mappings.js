import { el, formField, setBusy } from './dom.js';

function input(value = '', required = false, maxLength = 256) {
  const field = el('input');
  Object.assign(field, {value, required, maxLength, spellcheck:false, autocomplete:'off'});
  return field;
}

function pair(...controls) {
  const row = el('div', undefined, 'sharing-defaults');
  row.append(...controls);
  return row;
}

function select(options, placeholder, required = false) {
  const field = el('select');
  field.required = required;
  field.add(new Option(placeholder, ''));
  for (const [id, name] of options) field.add(new Option(name, id));
  return field;
}

function mappingSection(tools, search) {
  const section = el('section', undefined, 'stack');
  const choices = tools.map(t => [t.id, t.name]);
  const picker = select(choices, search ? 'Select a search tool' : 'Search only', search);
  const settings = el('div', undefined, 'stack');
  section.append(formField(search ? 'Search tool' : 'Read tool', picker), settings);
  let read;

  function draw() {
    settings.replaceChildren();
    read = null;
    const tool = tools.find(t => t.id === picker.value);
    if (!tool) return;
    const props = Object.entries(tool.input_schema.properties || {});
    const required = tool.input_schema.required || [];
    const available = props.filter(([key, schema]) => schema &&
      (schema.type === 'string' || schema.type === 'integer')).map(([key]) => [key, key]);
    const args = available.filter(([key]) => !search || tool.input_schema.properties[key]?.type === 'string');
    const argument = select(args, 'Select an input', true);
    const guess = search ? ['q', 'query', 'search', 'text'] : ['id', 'item_id', 'itemId', 'key'];
    argument.value = guess.find(key => args.some(([name]) => name === key)) || '';
    const schema = el('details', undefined, 'tool-schema');
    schema.append(el('summary', 'Input schema'),
      el('pre', JSON.stringify(tool.input_schema, null, 2), 'proposal-body'));
    const items = input(search ? '' : '$', true);
    items.placeholder = search ? 'results.items or $' : 'item or $';
    settings.append(schema, pair(
      formField(search ? 'Query argument' : 'Item ID argument', argument),
      formField(search ? 'Results list' : 'Item location', items)));
    const fields = {native_id:input('id', true), title:input('title', true),
      summary:input(search ? '' : 'body', !search), url:input(), sender:input(), date:input()};
    fields.summary.placeholder = search ? 'Optional' : 'body';
    fields.url.placeholder = 'Optional';
    settings.append(el('p', 'Fields below start inside each item. Use a dot for nested keys, such as author.name.', 'field-hint'),
      pair(formField('Item ID field', fields.native_id), formField('Title field', fields.title)),
      pair(formField(search ? 'Snippet field' : 'Body field', fields.summary), formField('Source URL field', fields.url)));
    const more = el('details', undefined, 'accordion-details');
    const inner = el('div', undefined, 'stack');
    const fixed = el('textarea');
    Object.assign(fixed, {rows:2, maxLength:2048, placeholder:'{"limit":20}', autocomplete:'off', spellcheck:false});
    const optional = available.filter(([key]) => !required.includes(key));
    const cursor = select(optional, 'No pagination');
    const next = input();
    next.placeholder = 'page.next';
    const update = () => { next.disabled = !cursor.value; next.required = !!cursor.value; };
    cursor.addEventListener('change', update);
    update();
    const others = required.filter(name => name !== argument.value);
    more.open = !!others.length;
    more.append(el('summary', search ? 'More fields, pagination and fixed inputs' : 'More fields and fixed inputs'), inner);
    inner.append(pair(formField('Sender field', fields.sender), formField('Date field', fields.date)));
    if (search) inner.append(pair(formField('Cursor argument', cursor), formField('Next cursor from root', next)));
    inner.append(formField('Fixed inputs', fixed,
      'Optional JSON object with other required text, integer or true/false arguments. No credentials.'));
    settings.append(more);
    read = () => {
      const values = Object.fromEntries(Object.entries(fields)
        .map(([k, field]) => [k, field.value.trim()]).filter(([, value]) => value));
      const result = {tool:tool.id, argument:argument.value, items:items.value.trim(), fields:values};
      if (cursor.value) Object.assign(result, {cursor_arg:cursor.value, cursor_path:next.value.trim()});
      if (fixed.value.trim()) {
        let object;
        try { object = JSON.parse(fixed.value); } catch { /* handled below */ }
        if (!object || typeof object !== 'object' || Array.isArray(object)) {
          more.open = true;
          fixed.focus();
          throw new Error('Enter fixed inputs as a JSON object.');
        }
        result.fixed = object;
      }
      return result;
    };
  }
  picker.addEventListener('change', draw);
  return {section, read:() => read?.(), name:() => picker.selectedOptions[0].textContent};
}

export function openMapping(ui, source) {
  const tools = source.tools.filter(t => t.read_only && !t.requires_review);
  const form = el('form', undefined, 'stack settings-form');
  const title = 'Map tools to an account';
  form.append(el('strong', source.label),
    el('p', 'Make structured results available in account search. Only GET operations and MCP tools marked read-only are eligible.', 'field-hint'));
  if (!tools.length) {
    form.append(el('p', 'No eligible tools. Check the API operations or reconnect a server that advertises read-only tools.', 'alert-info'));
    ui.showSetup(title, form);
    return;
  }
  const label = input(source.label, true, 80);
  const identity = input('', true, 80);
  identity.placeholder = 'e.g. Work support';
  const search = mappingSection(tools, true);
  const read = mappingSection(tools, false);
  const warning = 'Each app needs the new account permission and Allow on the matching tool. Allow also lets the app call that tool directly and receive its full result.';
  form.append(pair(formField('Account name', label), formField('Identity shown on results', identity)),
    el('p', 'These labels are yours. Verify the source account separately. Use $ for the JSON root or a path such as data.results.', 'field-hint'),
    search.section, read.section, el('p', warning, 'alert-warning'));
  const error = el('p', '', 'alert-error');
  error.setAttribute('role', 'alert');
  error.hidden = true;
  const submit = el('button', 'Review mapping', 'btn btn-primary');
  submit.type = 'submit';
  form.append(error, submit);
  form.addEventListener('invalid', e => { const box = e.target.closest('details'); if (box) box.open = true; }, true);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    error.hidden = true;
    const done = setBusy(submit, true, 'Reviewing…');
    try {
      const data = {confirm:true, source:source.id, label:label.value.trim(), identity:identity.value.trim(),
        search:search.read()};
      const selected = read.read();
      if (selected) data.read = selected;
      const meta = el('dl', undefined, 'proposal-meta');
      for (const [key, value] of [['Source', source.label], ['Account', data.label], ['Identity', data.identity],
                                  ['Search', search.name()], ['Read', read.name()]]) {
        meta.append(el('dt', key), el('dd', value));
      }
      const nodes = [meta, el('p', warning, 'alert-warning'),
        el('p', 'Saving creates a private read-only account. Existing grants stay unchanged. Verify the publisher’s read-only claim before sharing.', 'field-hint')];
      for (const [name, spec] of [['Search fields', data.search], ['Read fields', data.read]]) {
        if (!spec) continue;
        const details = el('details', undefined, 'tool-schema');
        const {tool, ...paths} = spec;
        details.append(el('summary', name), el('pre', JSON.stringify(paths, null, 2), 'proposal-body'));
        nodes.push(details);
      }
      if (!await ui.askConfirm({title:'Create mapped account?', bodyNodes:nodes, confirmText:'Create account'})
          || !form.isConnected) return;
      await ui.ownerCall('add_mapping', data);
      if (form.isConnected) ui.closeSetup();
      await ui.refreshOwnerData();
      ui.showNotice('Added ' + data.label + '. Share both the account and tools in App access.', 'success');
    } catch (err) {
      error.textContent = err.message || 'Review the selected tools and fields.';
      error.hidden = false;
      error.scrollIntoView({block:'nearest'});
    } finally {
      done();
    }
  });
  ui.showSetup(title, form);
}
