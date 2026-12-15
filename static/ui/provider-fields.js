import { el, formField } from './dom.js';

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
