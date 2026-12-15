import { el, formField, setBusy } from './dom.js';

function entry(field) {
  const input = el(field.options?.length ? 'select' : 'input');
  if (field.options?.length) {
    for (const option of field.options) input.add(new Option(option, option));
  } else {
    // Ports and account IDs are digit strings. Preserve leading zeroes.
    input.type = field.type === 'number' ? 'text' : field.type;
    if (field.type === 'number') Object.assign(input, {pattern:'[0-9]+', inputMode:'numeric'});
    input.placeholder = field.placeholder || '';
    input.maxLength = field.limit;
  }
  Object.assign(input, {required:field.required, autocomplete:'off', spellcheck:false, value:field.default || ''});
  return input;
}

export function sourceAccountForm(provider, ui, initial = {}) {
  const { ownerCall, askConfirm, refreshOwnerData, closeConnectDialog, showNotice } = ui;
  const form = el('form', undefined, 'stack source-account-form');
  form.autocomplete = 'off';
  const label = entry({type:'text', required:true, limit:100, placeholder:'Work or University'});
  const fields = provider.fields.map(field => [field, entry(field)]);
  if (typeof initial?.label === 'string') label.value = initial.label.slice(0, 100);
  for (const [field, input] of fields) {
    if (field.type === 'password') continue;
    const value = initial?.settings?.[field.key];
    if (typeof value === 'string' && value.length <= field.limit &&
        (!field.options?.length || field.options.includes(value))) input.value = value;
  }
  form.append(el('h3', provider.name), el('p', provider.guide, 'field-hint'),
    formField('Account label', label, 'Choose a name you’ll recognize in your apps.'));
  for (const [field, input] of fields) form.append(formField(field.label, input, field.hint));
  const notice = el('p', provider.supports_write
    ? 'Replies need a separate app grant and your approval of each recipient and message.'
    : 'Read-only. You choose which apps can search and read this account after it connects.', 'alert-info');
  const error = el('p', undefined, 'alert-error');
  error.setAttribute('role', 'alert');
  error.hidden = true;
  const button = el('button', 'Review account', 'btn btn-primary');
  button.type = 'submit';
  form.append(notice, error, button);

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    const name = label.value.trim();
    if (!name) return label.focus();
    const settings = {};
    const facts = el('dl', undefined, 'proposal-meta source-account-review');
    facts.append(el('dt', 'Account'), el('dd', name));
    for (const [field, input] of fields) {
      const secret = field.type === 'password';
      const value = secret ? input.value : input.value.trim();
      if (field.required && !value) return input.focus();
      settings[field.key] = value;
      if (value && !secret) facts.append(el('dt', field.label), el('dd', value));
    }
    const request = {provider:provider.id, label:name, settings, confirm:true};
    error.hidden = true;
    const confirmed = await askConfirm({
      title:'Connect ' + provider.name + '?', confirmText:'Verify and connect',
      bodyNodes:[facts, el('p', provider.guide, 'field-hint'), notice.cloneNode(true)]
    });
    if (!confirmed || !form.isConnected) return;
    const done = setBusy(button, true, 'Verifying…');
    for (const [field, input] of fields) if (field.type === 'password') input.value = '';
    try {
      await ownerCall('connect_source_account', request);
      if (form.isConnected) closeConnectDialog();
      await refreshOwnerData();
      showNotice('Connected ' + name + ' (' + provider.name + ').', 'success');
    } catch (err) {
      if (form.isConnected) {
        error.textContent = err.message || 'Unable to verify this account.';
        error.hidden = false;
        error.scrollIntoView({block:'nearest'});
      } else {
        showNotice(err.message || 'Refresh your accounts to check the connection.', 'error');
      }
    } finally {
      done();
    }
  });
  return form;
}
