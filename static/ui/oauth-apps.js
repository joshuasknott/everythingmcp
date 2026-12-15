import { el, formField, setBusy } from './dom.js';

export function chooseApplication(p, readiness, { ownerCall, askConfirm, onChange }) {
  const mount = el('div', undefined, 'stack oauth-apps');
  const apps = readiness.oauth_apps;
  const select = el('select');
  const hint = p.prefix === 'GOOGLE'
    ? 'For separate Personal projects, add one application per Google identity. Register this connector’s callback with the selected application.'
    : 'Register this connector’s callback with your selected application. Each account keeps its own sign-in at refresh.';
  const remove = el('button', 'Remove unused application', 'btn btn-secondary btn-sm');
  remove.type = 'button';
  mount.append(formField('Sign-in application', select, hint), remove);

  const setup = el('details', undefined, 'accordion-details');
  const create = el('form', undefined, 'stack');
  create.autocomplete = 'off';
  const textInput = (maxLength, type = 'text') => Object.assign(el('input'),
    { maxLength, type, spellcheck: false, required: true, autocomplete: 'off' });
  const label = textInput(80);
  label.placeholder = 'Work or University';
  const client = textInput(4096);
  const secret = textInput(4096, 'password');
  const error = el('p', undefined, 'alert-error');
  error.hidden = true;
  error.setAttribute('role','alert');
  const status = el('p', undefined, 'field-hint');
  status.setAttribute('role','status');
  function fail(message) {
    error.textContent = message;
    error.hidden = false;
  }
  if (p.prefix === 'GOOGLE') {
    const file = Object.assign(el('input'), {type:'file', accept:'.json,application/json'});
    file.addEventListener('change', async () => {
      const item = file.files[0];
      if (!item) return;
      error.hidden = true;
      client.value = secret.value = '';
      try {
        if (item.size > 32768) throw new Error();
        const json = JSON.parse(await item.text());
        if (file.files[0] !== item || !create.isConnected) return;
        const app = json.web || json.installed;
        if (typeof app?.client_id !== 'string' || typeof app.client_secret !== 'string'
            || !app.client_id.endsWith('.apps.googleusercontent.com') || !app.client_secret.trim()
            || app.client_id.length > 4096 || app.client_secret.length > 4096) throw new Error();
        client.value = app.client_id;
        secret.value = app.client_secret;
        if (!label.value && typeof app.project_id === 'string') label.value = app.project_id.slice(0,80);
      } catch {
        fail('Choose a Google OAuth client JSON, or enter the client ID and secret below.');
      } finally {
        if (file.files[0] === item) file.value = '';
      }
    });
    create.append(formField('Google client JSON (optional)', file, 'Hitch reads the file here. Only the ID and secret are saved with your label.'));
  }
  const save = el('button', 'Save application', 'btn btn-secondary');
  save.type = 'submit';
  create.append(formField('Application name', label), formField('Client ID', client), formField('Client secret', secret), save);
  setup.append(el('summary', 'Add a sign-in application'), create);
  mount.append(setup, status, error);

  function selectApp() {
    const selected = apps.find(a => a.id === select.value);
    remove.hidden = !selected || !!selected.accounts;
    status.textContent = selected?.accounts ? 'Used by ' + selected.accounts + (selected.accounts === 1 ? ' account.' : ' accounts.') : '';
    onChange(select.value, Boolean(selected || p.configured));
  }
  function render(value) {
    select.replaceChildren();
    if (p.configured) select.add(new Option('Installation default', ''));
    for (const app of apps.filter(a => a.family === p.prefix)) select.add(new Option(app.label, app.id));
    if (!select.length) select.add(new Option('Add an application to continue', ''));
    if (value) select.value = value;
    select.disabled = select.length === 1 && !select.value && !p.configured;
    selectApp();
  }
  select.addEventListener('change', selectApp);
  create.addEventListener('submit', async event => {
    event.preventDefault();
    if (save.disabled) return;
    error.hidden = true;
    const name = label.value.trim();
    if (!name) return label.focus();
    if (!await askConfirm({title: 'Save this sign-in?', confirmText: 'Save sign-in',
      bodyNodes: [el('p', name + ' · ' + p.prefix), el('p', 'Hitch encrypts these client credentials locally. You’ll still choose the account and review its permissions before connecting.')]}) || !create.isConnected) return;
    const done = setBusy(save, true, 'Saving…');
    try {
      const req = {label:name, client_id:client.value.trim(), client_secret:secret.value.trim(), family:p.prefix, confirm:true};
      secret.value = '';
      const saved = await ownerCall('oauth_app_add', req);
      apps.push(saved);
      if (!create.isConnected) return;
      create.reset();
      setup.open = false;
      render(saved.id);
      select.focus();
    } catch (err) { fail(err.message); } finally { done(); }
  });
  remove.addEventListener('click', async () => {
    const app = apps.find(a => a.id === select.value);
    if (!app || app.accounts || remove.disabled) return;
    if (!await askConfirm({title:'Remove ' + app.label + '?', confirmText:'Remove application', danger:true,
      bodyNodes:[el('p','This removes the saved credentials from Hitch. The provider keeps your project.')]}) || !remove.isConnected) return;
    const done = setBusy(remove, true, 'Removing…');
    error.hidden = true;
    try {
      await ownerCall('oauth_app_delete', {id:app.id, confirm:true});
      apps.splice(apps.indexOf(app), 1);
      render();
    } catch (err) { fail(err.message); } finally { done(); }
  });
  render();
  return mount;
}
