import { el, formField, setBusy } from './dom.js';

function base(provider, values) {
  if (provider.kind === 'openai') return 'https://api.openai.com/v1';
  if (provider.kind === 'anthropic') return 'https://api.anthropic.com/v1';
  const region = values.region;
  const vertexHost = (region === 'global' ? '' : region + '-') + 'aiplatform.googleapis.com';
  return provider.endpoint.replace(/{([a-z_]+)}/g, (_, name) =>
    name === 'vertex_host' ? vertexHost : String(values[name] || '{' + name + '}'));
}

export function apiFields(launch, provider, key, timeout) {
  const kind = provider.kind;
  const controls = {};
  function field(name, label, options = {}, hint) {
    const control = el('input');
    Object.assign(control, {required:true, maxLength:63, spellcheck:false, autocomplete:'off', ...options});
    controls[name] = control;
    launch.append(formField(label, control, hint));
  }
  function select(name, label, values, hint) {
    const control = el('select');
    for (const value of values) control.add(new Option(value, value));
    controls[name] = control;
    launch.append(formField(label, control, hint));
  }
  if (provider.port) {
    key.required = false;
    field('port', 'Server port', {type:'number', min:1024, max:65535, step:1, value:provider.port});
  }
  if (kind === 'compatible') {
    field('base_url', 'API base URL', {type:'url', maxLength:512, placeholder:'https://api.example.com/v1',
      pattern:'https://[^@?#%\\\\]+'},
      'Include the API version. Leave out credentials, query strings and the chat path.');
    select('token_field', 'Output limit parameter', ['max_completion_tokens', 'max_tokens'],
      'Use the field your server supports. Hitch sends one request without retrying a different parameter.');
  }
  if (kind === 'azure_openai') field('resource', 'Resource name', {placeholder:'my-resource'});
  if (kind === 'qwen') {
    field('workspace', 'Workspace ID', {placeholder:'ws-example'});
    select('region', 'Region', provider.regions);
  }
  if (kind === 'bedrock') field('region', 'AWS region', {placeholder:'us-east-1'});
  if (kind === 'vertex') {
    field('project', 'Google Cloud project ID', {placeholder:'my-project'});
    field('region', 'Location', {placeholder:'global or us-central1'});
  }
  const read = () => {
    const config = {kind, api_key:key.value.trim(), timeout:timeout.valueAsNumber};
    for (const [name, control] of Object.entries(controls)) {
      config[name] = control.type === 'number' ? control.valueAsNumber : control.value.trim();
    }
    return config;
  };
  if (kind !== 'compatible') {
    const address = el('p', '', 'field-hint');
    const refresh = () => { address.textContent = base(provider, read()); };
    refresh();
    launch.addEventListener('input', refresh);
    launch.append(address);
  }
  const label = provider.port ? 'Local API key' : kind === 'vertex' ? 'OAuth access token' : 'API key';
  const hint = provider.port ? 'Optional. Use a key just for this server.'
    : kind === 'vertex' ? 'Paste the access token without the Bearer prefix.'
    : 'Use a dedicated key with spending limits on the provider account.';
  launch.append(formField(label, key, hint));
  return read;
}

export function apiReview(provider, config, checking, add) {
  add('API base', base(provider, config));
  if (provider.kind === 'bedrock') add('Model check', 'https://bedrock.' + config.region + '.amazonaws.com');
  add('Credential', config.api_key ? 'Supplied' : 'None');
  if (config.token_field) add('Output parameter', config.token_field);
  const nodes = [];
  if (provider.port) nodes.push(el('p', 'Trust the server on this port before continuing. It can forward prompts to other services.', 'alert-warning'));
  if (provider.kind === 'compatible') nodes.push(el('p', 'This custom server receives the key and can read every prompt sent to this profile.', 'alert-warning'));
  if (checking) {
    nodes.push(el('p', 'Hitch will request the provider’s model list with the supplied credential. This sends no prompt and leaves the profile unsaved.', 'field-hint'));
  } else {
    if (!provider.port) nodes.push(el('p', 'Tasks may send data to the provider and incur charges. Set spending limits on the account before sharing.', 'alert-warning'));
    nodes.push(el('p', 'This profile starts private. Choose apps in App access. Model APIs cannot use shared tools.', 'field-hint'));
  }
  return nodes;
}

function cardUrl(config) {
  return new URL(config.rpc_url).origin + '/.well-known/agent-card.json';
}

export function remoteReview(config, checking, add) {
  add('Public agent card', cardUrl(config));
  if (checking) return [el('p', 'Hitch retrieves the public card without credentials. No task is sent.', 'field-hint')];
  add('Task endpoint', config.rpc_url);
  add('A2A version', config.protocol);
  add('Bearer token', config.api_key ? 'Supplied' : 'None');
  return [
    el('p', 'The remote agent can use its own permissions, services and paid models. Only share this profile with apps you trust to request that work.', 'alert-warning'),
    el('p', 'Each task starts a fresh conversation. Hitch checks the public card before sending a prompt or token. Shared tools stay disconnected.', 'field-hint')
  ];
}

export function remoteFields(form, ui, submit, key, timeout, url = '') {
  const endpoint = el('input');
  endpoint.value = url;
  Object.assign(endpoint, {type:'url', required:true, placeholder:'https://agent.example.com/rpc',
    autocomplete:'off', spellcheck:false, maxLength:512, pattern:'https://[^@?#%\\\\]+'});
  const version = el('select');
  for (const id of ['1.0', '0.3']) version.add(new Option(id, id));
  key.required = false;
  const read = () => ({kind:'a2a', rpc_url:endpoint.value.trim(), protocol:version.value,
    api_key:key.value.trim(), timeout:timeout.valueAsNumber});
  const check = el('button', 'Check agent card', 'btn btn-secondary btn-sm');
  check.type = 'button';
  const bar = el('div', undefined, 'row-wrap');
  bar.append(check, el('span', 'Find a supported endpoint without sharing your token.', 'field-hint'));
  const info = el('div', undefined, 'stack agent-discovery');
  const status = el('p');
  status.setAttribute('role', 'status');
  const choices = el('div', undefined, 'stack');
  info.append(bar, status, choices);
  let revision = 0;
  function invalidate() {
    revision++;
    choices.replaceChildren();
    if (status.textContent) {
      status.className = 'field-hint';
      status.textContent = 'Settings changed. Check the agent card again.';
    }
  }
  for (const field of [endpoint, version, key, timeout]) field.addEventListener('input', invalidate);
  check.addEventListener('click', async () => {
    if (!endpoint.reportValidity() || !timeout.reportValidity()) return;
    const draft = revision;
    const profile = read();
    let done;
    try {
      const confirmed = await ui.askConfirm({title:'Check the public agent card?',
        bodyNodes:[el('p', cardUrl(profile)), el('p', 'Hitch checks the advertised service without sending a task or token.', 'field-hint')],
        confirmText:'Run check'});
      if (!confirmed || !check.isConnected || draft !== revision) return;
      done = setBusy(check, true, 'Checking…');
      submit.disabled = true;
      choices.replaceChildren();
      const result = await ui.ownerCall('discover_agent', {profile, confirm:true});
      if (draft !== revision || !check.isConnected) return;
      status.className = result.ok ? 'alert-success' : 'alert-warning';
      status.textContent = result.message;
      for (const option of result.interfaces || []) {
        const row = el('div', undefined, 'row-wrap');
        const choose = el('button', 'Use A2A ' + option.protocol, 'btn btn-secondary btn-sm');
        choose.type = 'button';
        choose.addEventListener('click', () => {
          endpoint.value = option.rpc_url;
          version.value = option.protocol;
          invalidate();
          check.focus();
        });
        row.append(el('code', option.rpc_url), choose);
        choices.append(row);
      }
    } catch (error) {
      if (draft === revision && check.isConnected) {
        status.className = 'alert-error';
        status.textContent = error.message || 'Could not check the card.';
      }
    } finally {
      if (done && check.isConnected) {
        done();
        submit.disabled = false;
        if (draft === revision) info.scrollIntoView({block:'nearest'});
      }
    }
  });
  form.append(formField('Task endpoint', endpoint, 'For a public agent card, choose Check agent card and select its JSON-RPC endpoint.'),
    formField('A2A version', version), info,
    formField('Bearer token', key, 'Optional. Use a dedicated token for this agent.'),
    formField('Timeout in seconds', timeout),
    el('p', 'Hitch can stop waiting and request cancellation. Work already started on the remote service may still finish.', 'field-hint'));
  return () => {
    const settings = read();
    if (settings.rpc_url === cardUrl(settings)) {
      throw new Error('Check the agent card and choose an advertised task endpoint before saving.');
    }
    return settings;
  };
}
