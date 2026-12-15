import { el, makeIcon, formField, setBusy, glyph, sourceLink } from './dom.js';
import { apiFields, apiReview, remoteFields, remoteReview } from './provider-fields.js';

const agentTypes = {
  codex: {title: 'Codex', kind: 'acp', program: 'codex-acp', icon: 'codex',
    docs: 'https://github.com/agentclientprotocol/codex-acp',
    signIn: 'Under Working folder and environment, set CODEX_HOME to a separate folder signed in with codex login. For API access, add CODEX_API_KEY and use the method api-key.'},
  claude: {title: 'Claude Code', kind: 'acp', program: 'claude-agent-acp', icon: 'claude',
    docs: 'https://github.com/agentclientprotocol/claude-agent-acp',
    signIn: 'Under Working folder and environment, set CLAUDE_CONFIG_DIR to a dedicated signed-in profile. For API access, add ANTHROPIC_API_KEY.'},
  antigravity: {title: 'Antigravity', kind: 'acp', program: 'agy', arg: 'acp\n--process-per-session\n--disable-telemetry', icon: 'antigravity',
    docs: 'https://antigravity.google/docs/install/',
    signIn: 'For Gemini API access, set "modelProvider": "gemini" in .gemini/antigravity-cli/settings.json under your profile home. Add GEMINI_API_KEY to the environment and use gemini-api-key.'},
  devin: {title: 'Devin', kind: 'acp', program: 'devin', arg: 'acp\n--process-model\nin-process', icon: 'devin',
    docs: 'https://docs.devin.ai/cli/reference/commands',
    signIn: 'Use devin auth login in the dedicated profile first. Verify the account before sharing. Use a current Devin CLI for the in-process option.'},
  acp: {title: 'Other ACP agent', kind: 'acp'},
  docker_acp: {title:'Offline ACP in Docker', kind:'docker_acp'},
  local_chat: {title: 'Local model', kind: 'local_chat'},
  openai: {title: 'OpenAI Responses', kind: 'openai'},
  anthropic: {title: 'Claude Messages', kind: 'anthropic', icon: 'claude'}
};

export function localEndpoint(port, path = '') {
  if (!Number.isInteger(port) || port < 1024 || port > 65535) return '';
  return 'http://127.0.0.1:' + port + '/v1' + path;
}

const toolTypes = {
  http: {title: 'MCP over HTTP', guide: 'Use a Streamable HTTP server. Hitch will read its tool list after you confirm.'},
  stdio: {title: 'MCP over stdio', guide: 'Use an installed MCP server. Hitch starts it to read the tool list after you confirm.'},
  local: {title: 'Local command', guide: 'The command receives one JSON object on standard input and returns text or JSON on standard output.'},
  plugin: {title: 'Plugin manifest', guide: 'Review a Hitch JSON manifest from a trusted source. Importing a manifest can start a program on this computer.'}
};

function textInput({type = 'text', required = false, placeholder = '', value = '', maxLength = 4096} = {}) {
  const field = el('input');
  Object.assign(field, {type, value, required, placeholder, maxLength, autocomplete: 'off', spellcheck: false});
  return field;
}

function numeric(value, min, max) {
  const field = textInput({type: 'number', required: true, value});
  Object.assign(field, {min, max, step: 1});
  return field;
}

function lines(placeholder, rows = 3) {
  const field = el('textarea');
  Object.assign(field, {rows, placeholder, autocomplete: 'off', spellcheck: false});
  return field;
}

function group(title) {
  const box = el('details', undefined, 'accordion-details');
  const fields = el('div', undefined, 'stack');
  box.append(el('summary', title), fields);
  return {box, fields};
}

function variables(keys = []) {
  const rows = el('div', undefined, 'stack env-rows');
  const add = el('button', 'Add variable', 'btn btn-secondary btn-sm');
  add.type = 'button';
  function append(key) {
    const row = el('div', undefined, 'env-row');
    const variable = textInput({placeholder: 'NAME', required: true, maxLength: 128});
    variable.value = key;
    const value = textInput({type: 'password', placeholder: 'Value', maxLength: 16384});
    variable.setAttribute('aria-label', 'Variable name');
    value.setAttribute('aria-label', 'Variable value');
    variable.pattern = '[A-Za-z_][A-Za-z0-9_]{0,127}';
    const remove = el('button', 'Remove', 'btn btn-ghost btn-sm');
    remove.type = 'button';
    remove.addEventListener('click', () => {
      row.remove();
      rows.dispatchEvent(new Event('input', {bubbles:true}));
      add.focus();
    });
    row.append(variable, value, remove);
    rows.insertBefore(row, add);
    return variable;
  }
  add.addEventListener('click', () => {
    const variable = append('');
    rows.dispatchEvent(new Event('input', {bubbles:true}));
    variable.focus();
  });
  rows.append(add);
  for (const key of keys) append(key);
  function read() {
    const entries = [...rows.querySelectorAll('.env-row')].map(row => {
      const [key, value] = row.querySelectorAll('input');
      return [key.value, value.value];
    });
    if (new Set(entries.map(([key]) => key.toUpperCase())).size !== entries.length) {
      throw new Error('Use each variable name only once.');
    }
    return Object.fromEntries(entries);
  }
  return {rows, read};
}

function detectedPath(detected, command, args) {
  const area = el('div', undefined, 'detected-path');
  const path = el('code', [detected.command, ...detected.args].join('\n'));
  const apply = el('button', 'Use detected path', 'btn btn-secondary btn-sm');
  apply.type = 'button';
  let prior;
  const reset = () => {
    prior = null;
    path.hidden = false;
    apply.textContent = 'Use detected path';
  };
  apply.addEventListener('click', () => {
    if (prior) {
      [command.value, args.value] = prior;
      reset();
    } else {
      prior = [command.value, args.value];
      command.value = detected.command;
      args.value = detected.args.join('\n');
      path.hidden = true;
      apply.textContent = 'Undo detected path';
    }
    area.dispatchEvent(new Event('input', {bubbles:true}));
  });
  command.addEventListener('input', reset);
  args.addEventListener('input', reset);
  area.append(apply, el('small', 'Sign-in unverified', 'field-hint'), path);
  return area;
}

function executable(form, preset, detected, initial = {}) {
  const command = textInput({required: true, placeholder: 'Absolute path to the executable'});
  const args = lines('One argument per line', 2);
  command.value = initial.command || '';
  args.value = initial.args?.join('\n') ?? preset?.arg ?? '';
  const cwd = textInput({placeholder: 'Absolute path or leave blank'});
  const env = variables(initial.envKeys);
  const process = group('Working folder and environment');
  if (initial.envKeys?.length) process.box.open = true;
  const guide = preset?.program
    ? 'For a script, choose its interpreter and put the script path first in Arguments.'
    : 'Use an absolute path. On Windows select an .exe or .com file. For a script, use its interpreter and put the script path first in Arguments.';
  if (detected?.command) form.append(detectedPath(detected, command, args));
  form.append(
    formField('Executable', command, guide),
    formField('Arguments', args, 'One argument per line, without shell quotes. Put credentials in environment variables.'),
    process.box
  );
  process.fields.append(
    formField('Working folder', cwd, 'Leave blank for a temporary folder. Only select a project you trust this program to access.'),
    el('h3', 'Environment variables'),
    el('p', 'Supply credentials only for this connection. Hitch starts with a limited environment.', 'field-hint'),
    env.rows
  );
  function read() {
    const config = {command: command.value.trim(), args: args.value.split('\n').filter(x => x.length), env: env.read()};
    if (cwd.value.trim()) config.cwd = cwd.value.trim();
    return config;
  }
  return read;
}

// Discovery belongs to the open form only. Launch settings can change while
// the agent is answering. Never apply a response to a later draft or preset.
function discovery({ownerCall, askConfirm}, launch, read, submit, {model, extras, auth, timeout, localModel, offline, provider}) {
  const check = el('button', localModel || provider ? 'Check models' : 'Check agent', 'btn btn-secondary btn-sm');
  check.type = 'button';
  const bar = el('div', undefined, 'row-wrap');
  bar.append(check, el('span', localModel || provider ? 'Optional. Check the catalogue without sending a prompt.'
    : offline ? 'Optional. Open an offline session to check models.' : 'Optional. Find models and sign-in methods.', 'field-hint'));
  const box = el('div', undefined, 'stack agent-discovery');
  const status = el('p');
  status.setAttribute('role', 'status');
  const choices = el('div', undefined, 'stack');
  const warning = el('p', 'Some chosen models were not listed. Verify their IDs before saving.', 'alert-warning');
  warning.hidden = true;
  box.append(bar, status, choices, warning);
  const picked = el('div', undefined, 'row-wrap picked-models');
  const additions = new Set();
  let revision = 0;
  let refresh = () => {};

  function invalidate() {
    revision++;
    if (!status.textContent) return;
    choices.replaceChildren();
    warning.hidden = true;
    refresh = () => {};
    status.className = 'field-hint';
    status.textContent = localModel || provider ? 'Server settings changed. Check again for current models.'
      : 'Launch settings changed. Check again for current options.';
  }
  launch.addEventListener('input', invalidate);
  timeout.addEventListener('input', invalidate);
  model.addEventListener('input', () => refresh());
  extras.addEventListener('input', () => refresh());

  function action(label, apply) {
    const button = el('button', label, 'btn btn-secondary btn-sm');
    button.type = 'button';
    button.addEventListener('click', apply);
    return button;
  }
  function renderPicked() {
    picked.replaceChildren();
    for (const id of additions) {
      const remove = action(id + ' ×', () => {
        additions.delete(id);
        renderPicked();
        refresh();
        extras.focus();
      });
      remove.setAttribute('aria-label', 'Remove model ' + id);
      picked.append(remove);
    }
  }
  function render(result) {
    status.className = result.ok ? 'alert-success' : 'alert-error';
    status.textContent = result.message || 'Unable to check this agent.';
    const methods = [...new Set(result.auth_methods || [])];
    const models = result.ok ? [...new Set(result.models || [])] : [];
    if (!localModel && !provider && methods.length) {
      const row = el('div', undefined, 'row-wrap');
      row.append(el('strong', 'Sign-in methods', 'field-hint'));
      for (const id of methods) {
        const use = action('Use ' + id, () => {
          auth.value = id;
          auth.closest('details').open = true;
          invalidate();
          auth.focus();
        });
        if (auth.value.trim() === id) {
          use.textContent = id + ' · Selected';
          use.disabled = true;
        }
        row.append(use);
      }
      choices.append(row);
    }
    if (!result.ok) return;
    if (provider && !models.length) return;
    if (!models.length) {
      choices.append(el('p', localModel ? 'No selectable models. Load a model with a simple ID, then check again.'
        : 'This agent did not list selectable models. Leave both model fields blank to use its default.', 'field-hint'));
    }
    const list = el('select');
    list.add(new Option('Choose a model…', ''));
    for (const id of models) list.add(new Option(id, id));
    const setDefault = action('Set default', () => {
      model.value = list.value;
      additions.delete(list.value);
      renderPicked();
      refresh();
      list.focus();
    });
    const allow = action('Also allow', () => {
      additions.add(list.value);
      renderPicked();
      refresh();
      list.focus();
    });
    const idLabel = el('code');
    if (models.length) {
      const row = el('div', undefined, 'row-wrap');
      row.append(formField('Advertised models', list), setDefault, allow);
      choices.append(row, idLabel);
      if (result.model) choices.append(el('small', 'Agent default on this check · ' + result.model, 'field-hint'));
    }
    refresh = () => {
      const current = model.value.trim();
      const allowed = new Set([current, ...extras.value.split(',').map(s => s.trim()), ...additions].filter(Boolean));
      warning.hidden = [...allowed].every(id => models.includes(id));
      setDefault.disabled = !list.value || current === list.value;
      allow.disabled = !current || !list.value || allowed.has(list.value);
      setDefault.textContent = list.value && current === list.value ? 'Default' : 'Set default';
      allow.textContent = allowed.has(list.value) ? 'Allowed' : 'Also allow';
      idLabel.textContent = list.value.length > 25 ? list.value : '';
    };
    list.addEventListener('change', refresh);
    refresh();
  }

  check.addEventListener('click', async () => {
    const invalid = launch.querySelector(':invalid') || (!timeout.validity.valid && timeout);
    if (invalid) return invalid.reportValidity();
    const draft = revision;
    let done;
    try {
      const profile = read();
      const confirmed = await askConfirm({
        title:provider ? 'Check the model catalogue?' :
          localModel ? 'Check models on this local server?' : 'Start this agent to check its options?',
        bodyNodes:review('', profile, true, true, provider), confirmText:'Run check'
      });
      if (!confirmed || !check.isConnected || draft !== revision) return;
      done = setBusy(check, true, 'Checking…');
      submit.disabled = true;
      choices.replaceChildren();
      warning.hidden = true;
      refresh = () => {};
      status.className = 'field-hint';
      status.textContent = provider ? 'Checking the catalogue…' : localModel ? 'Checking the local server…' : 'Opening an ACP session…';
      const result = await ownerCall('discover_agent', {profile, confirm:true});
      if (check.isConnected && draft === revision) render(result);
    } catch (error) {
      if (check.isConnected && draft === revision) render({ok:false, message:error.message});
    } finally {
      if (done && check.isConnected) {
        done();
        submit.disabled = false;
        if (draft === revision) box.scrollIntoView({block:'nearest'});
      }
    }
  });
  return {box, picked, additions};
}

function agentSettings(form, preset, ui, submit, detected, initial = {}) {
  const offline = preset.kind === 'docker_acp';
  const viaAcp = preset.kind === 'acp' || offline;
  const localModel = preset.kind === 'local_chat';
  const providers = ui.state.hitch.providers || [];
  const provider = !viaAcp && !localModel && providers.find(p => p.kind === preset.kind);
  const guide = localModel ? 'Use a trusted llama.cpp-compatible server on this computer. Local servers can forward prompts to other services.'
    : providers.find(p => p.kind === preset.kind)?.guide;
  const intro = el('div', undefined, 'connection-intro');
  intro.append(preset.icon ? makeIcon('/ui/assets/' + preset.icon + '.svg') : glyph(localModel || provider?.port ? 'laptop' : 'agents'),
    el('p', guide || (viaAcp ? 'Use an installed ACP agent.' : 'Use an API key for this profile.'), 'field-hint'));
  if (preset.docs) {
    const link = sourceLink(preset.docs);
    link.textContent = 'Setup guide ↗';
    const description = detected ? 'Check the launch path and sign-in method before sharing. '
      : 'Hitch could not find ' + preset.program + '. ' + (['codex','claude'].includes(preset.icon)
        ? 'Asking this agent for help requires its separate ACP adapter. ' : 'Install the CLI or enter its path. ');
    intro.lastChild.replaceChildren(description, link);
  }
  form.append(intro);
  let launchSettings, picker;
  const home = textInput({placeholder: 'Absolute path or leave blank'});
  const auth = textInput({maxLength: 256, placeholder: 'Optional method ID'});
  const key = textInput({type: 'password', required: !localModel});
  const cap = numeric(2048, 16, 64000);
  const model = textInput({required: !viaAcp, placeholder: viaAcp ? 'Agent default' : 'Exact model ID', maxLength: 256});
  const extras = textInput({placeholder: 'Separate model IDs with commas', maxLength: 25600});
  const timeout = numeric(initial.timeout ?? 180, 1, 3600);
  if (preset.kind === 'a2a') return remoteFields(form, ui, submit, key, timeout, initial.url);
  const launch = el('div', undefined, 'stack');
  if (localModel) {
    const port = numeric(8080, 1024, 65535);
    const portField = formField('Server port', port, localEndpoint(port.valueAsNumber));
    const destination = portField.querySelector('small');
    port.addEventListener('input', () => {
      destination.textContent = localEndpoint(port.valueAsNumber) || 'Use a port from 1024 to 65535.';
    });
    launch.append(portField, formField('Local API key', key, 'Optional. Use a key dedicated to this local server. Keep cloud provider keys out of this field.'));
    launchSettings = () => ({kind:'local_chat', port:port.valueAsNumber, api_key:key.value.trim(), timeout:timeout.valueAsNumber});
  } else if (offline) {
    const command = textInput({required:true, placeholder:'Absolute path to docker or docker.exe'});
    const image = textInput({required:true, placeholder:'sha256:…', maxLength:384});
    launch.append(formField('Docker CLI', command, 'Use a trusted Docker installation with a local Linux engine.'),
      formField('Pinned image', image, 'Use a full image ID or repository@sha256 digest already on this computer. Hitch never pulls images.'));
    launchSettings = () => ({kind:'docker_acp', command:command.value.trim(), image:image.value.trim(), timeout:timeout.valueAsNumber});
  } else if (viaAcp) {
    const command = executable(launch, preset, detected, initial);
    const login = group('Sign-in options');
    login.box.classList.add('agent-login');
    if (preset.signIn) login.fields.append(el('p', preset.signIn, 'field-hint'));
    login.fields.append(
      formField('Profile home', home, 'Use a dedicated folder already signed in to this agent. Leave blank for a temporary home.'),
      formField('Authentication method', auth, 'Use a non-interactive method ID advertised by the agent, if needed.')
    );
    launch.append(login.box);
    launchSettings = () => ({kind:'acp', ...command(), home:home.value.trim(),
      auth_method:auth.value.trim(), timeout:timeout.valueAsNumber});
  } else if (provider) {
    launchSettings = apiFields(launch, provider, key, timeout);
  }
  if (launchSettings) {
    picker = discovery(ui, launch, launchSettings, submit, {model, extras, auth, timeout, localModel, offline, provider});
    form.append(launch, picker.box);
  } else {
    form.append(formField('API key', key, 'Use a dedicated key with spending limits on the provider account.'));
  }
  form.append(
    formField('Default model', model, viaAcp
      ? 'Leave both model fields blank to use the agent default. Choose exact IDs supported by the agent.'
      : localModel ? 'Choose an advertised ID or enter it here. For a model path, start llama.cpp with a simple --alias.'
      : preset.kind === 'azure_openai' ? 'Enter the exact Azure deployment name.'
      : provider?.port ? 'Use an ID listed by this local server.'
      : 'Enter a model ID available to this API key.'),
    formField('Other allowed models', extras, 'Optional. Apps with access to this profile may choose any of these models.')
  );
  if (picker) form.append(picker.picked);
  if (!viaAcp) form.append(formField('Maximum output tokens', cap, localModel
    ? 'Limits generated output per request.' : 'Limits generated output per request. Other usage can also be billed.'));
  form.append(formField('Timeout in seconds', timeout));
  return () => {
    const settings = {model: model.value.trim()};
    const extraModels = extras.value.split(',').map(v => v.trim()).filter(Boolean);
    if (picker) extraModels.push(...picker.additions);
    if (!settings.model && extraModels.length) throw new Error('Choose a default model before adding more model IDs.');
    settings.models = Array.from(new Set([settings.model, ...extraModels].filter(Boolean)));
    if (settings.models.length > 100) throw new Error('Choose up to 100 models, including the default.');
    if (viaAcp) return {...settings, ...launchSettings()};
    if (provider) return {...settings, ...launchSettings(), max_output_tokens:cap.valueAsNumber};
    if (localModel) {
      if (!settings.model || settings.models.some(id => !/^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,255}$/.test(id))) {
        throw new Error('Use a simple model ID starting with a letter or number. Set --alias in llama.cpp if the server reports a file path.');
      }
      return {...settings, ...launchSettings(), max_output_tokens:cap.valueAsNumber};
    }
    return {...settings, kind:preset.kind, timeout:timeout.valueAsNumber, api_key:key.value.trim(), max_output_tokens:cap.valueAsNumber};
  };
}

function parse(text, description) {
  let data;
  try { data = JSON.parse(text); } catch { throw new Error('Use valid JSON for ' + description + '.'); }
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Use a JSON object for ' + description + '.');
  return data;
}

function toolSettings(form, kind, initial = {}) {
  const extra = new Map();
  const url = textInput({type:'url', required:true, placeholder:'https://example.org/mcp'});
  url.value = initial.url || '';
  const access = el('select');
  const protocol = el('select');
  const client = textInput({maxLength:2048, placeholder:'Automatic when supported'});
  const secret = textInput({type:'password', maxLength:4096});
  const scopes = textInput({maxLength:2048, placeholder:'Requested by the provider'});
  const token = textInput({type:'password', maxLength:16384});
  const name = textInput({required: true, maxLength:128});
  const description = textInput({maxLength:8192});
  const schema = lines('JSON Schema with type object', 5);
  const timeout = numeric(initial.timeout ?? 60, 1, 600);
  let command;
  form.append(el('p', toolTypes[kind].guide, 'field-hint'));
  if (kind === 'http') {
    if (initial.publicOnly) {
      url.pattern = 'https://.+';
      form.append(el('p', 'This connection requires a public HTTPS server. Confirm the domain before entering credentials.', 'alert-info'));
    }
    access.add(new Option('No sign-in or bearer token', 'direct'));
    access.add(new Option('Sign in with OAuth', 'oauth'));
    const manual = formField('Bearer token', token, 'Optional. Use a dedicated token for this server.');
    const options = group('OAuth settings');
    options.fields.append(
      formField('Scopes', scopes, 'Optional. Separate names with spaces. Review permissions before you sign in.'),
      formField('Client ID', client, 'If you have a registered app, enter its ID and use this callback.'),
      el('span',location.origin + '/tools/oauth/callback','field-hint'),
      formField('Client secret', secret, 'Only if the registered app requires one. Check the token endpoint before continuing.')
    );
    options.box.hidden = true;
    access.addEventListener('change', () => {
      const oauth = access.value === 'oauth';
      manual.hidden = token.disabled = oauth;
      options.box.hidden = !oauth;
      if (oauth) token.value = '';
      else secret.value = '';
    });
    protocol.add(new Option('MCP 2025 · Standard session', 'legacy'));
    protocol.add(new Option('MCP 2026-07-28 · Public HTTPS', 'modern'));
    if (initial.modern) protocol.value = 'modern';
    form.append(formField('Server URL', url, 'Leave credentials, query strings and fragments out of the URL.'),
      formField('MCP protocol', protocol, 'Use the version your server supports. Local loopback HTTP requires a standard session.'),
      formField('Server access', access), manual, options.box);
    if (initial.oauth) {
      access.value = 'oauth';
      access.dispatchEvent(new Event('change'));
      scopes.value = initial.scopes || '';
      options.box.open = Boolean(initial.registeredClient || initial.scopes);
    }
  } else {
    command = executable(form, null, null, kind === 'stdio' ? initial : {...initial, envKeys:[]});
    if (kind === 'local') {
      schema.value = JSON.stringify({type:'object', properties:{}, additionalProperties:false}, null, 2);
      schema.required = true;
      form.append(
        formField('Tool name', name, 'Use letters, numbers, periods, underscores or dashes.'),
        formField('Description', description, 'Tell apps what this tool does and when to use it.'),
        formField('Input schema', schema, 'A JSON Schema object that defines allowed arguments. The default accepts an empty object.')
      );
    }
  }
  if (kind === 'http' || kind === 'stdio') {
    const more = group('Resources and prompts');
    more.fields.append(el('p', 'Optionally list these alongside tools. Hitch saves names and descriptions. Each item starts private.', 'field-hint'));
    for (const [flag, title] of [['import_resources', 'List resources'], ['import_prompts', 'List prompts']]) {
      const input = el('input');
      input.type = 'checkbox';
      input.autocomplete = 'off';
      extra.set(flag, input);
      const row = el('label', undefined, 'share-link');
      row.append(input, el('span', title));
      more.fields.append(row);
    }
    more.fields.append(el('p', 'Allow enables direct requests in compatible apps. Ask requires review through invoke_tool. Check prompts before using them.', 'field-hint'));
    form.append(more.box);
  }
  form.append(formField('Timeout in seconds', timeout));
  return () => {
    const settings = {kind, timeout: timeout.valueAsNumber};
    for (const [flag, input] of extra) if (input.checked) settings[flag] = true;
    if (kind === 'http') {
      if (protocol.value === 'modern') {
        if (!url.value.startsWith('https://')) throw new Error('MCP 2026-07-28 requires public HTTPS.');
        settings.modern = true;
        settings.public_only = true;
      }
      if (access.value === 'oauth' && secret.value.trim() && !client.value.trim()) {
        throw new Error('Enter the registered client ID for this secret.');
      }
      const auth = access.value === 'oauth'
        ? {oauth:{client_id:client.value.trim(), secret:secret.value.trim(), scopes:scopes.value.trim()}}
        : {token:token.value.trim()};
      return {...settings, url:url.value.trim(), ...auth, ...(initial.publicOnly ? {public_only:true} : {})};
    }
    if (kind === 'stdio') return {...settings, ...command()};
    return {...settings, ...command(), name:name.value.trim(), description:description.value.trim(), input_schema:parse(schema.value,'the input schema')};
  };
}

function pluginSettings(form) {
  const input = lines('Paste a Hitch plugin manifest', 7);
  input.required = true;
  input.maxLength = 140000;
  const file = textInput({type:'file'});
  file.accept = '.json,application/json';
  const error = el('p', undefined, 'alert-error');
  error.hidden = true;
  file.addEventListener('change', async () => {
    error.hidden = true;
    const selected = file.files[0];
    if (!selected) return;
    input.value = '';
    try {
      if (selected.size > 140000) throw new Error();
      const value = await selected.text();
      if (file.files[0] === selected) input.value = value;
    } catch {
      error.textContent = 'Choose a readable manifest up to 140 KB.';
      error.hidden = false;
    }
  });
  const example = group('Manifest example');
  example.fields.append(el('pre', JSON.stringify({
    label: 'Example server', config: {kind: 'http', url: 'https://example.org/mcp'}
  }, null, 2)));
  form.append(el('p', toolTypes.plugin.guide, 'field-hint'),
    formField('Choose a JSON file', file), error,
    formField('Plugin manifest', input, 'Use a label and an MCP or local tool config. Review the whole file, including any commands, before continuing.'),
    example.box);
  return () => {
    const {label, config, ...other} = parse(input.value, 'the manifest');
    if (typeof label !== 'string' || !label.trim() || Object.keys(other).length ||
        !config || !['http','stdio','local'].includes(config.kind)) {
      throw new Error('The manifest must contain a label and a config with kind “http”, “stdio” or “local”.');
    }
    if ('import_resources' in config || 'import_prompts' in config) {
      throw new Error('Choose MCP over HTTP or stdio to opt in to resources and prompts yourself.');
    }
    return {label, config};
  };
}

// The confirmation renders the destination and launch command from the exact
// submitted values. API keys, server tokens and environment values stay hidden.
function review(label, config, isAgent, checking = false, provider) {
  const local = ['acp', 'stdio', 'local'].includes(config.kind);
  const localModel = isAgent && config.kind === 'local_chat';
  const details = el('dl', undefined, 'proposal-meta');
  function add(title, value) {
    if (value != null && value !== '') details.append(el('dt', title), el('dd', String(value)));
  }
  add('Connection', label);
  add('Type', config.kind === 'acp' ? 'ACP agent' : isAgent ? provider?.name || agentTypes[config.kind].title : toolTypes[config.kind].title);
  if (config.kind === 'docker_acp') {
    add('Docker CLI', config.command);
    add('Image', config.image);
    add('Limits', '1 CPU, 1 GiB memory, 128 processes');
  }
  if (local) {
    add('Executable', config.command);
    add('Arguments', JSON.stringify(config.args || []));
    add('Working folder', config.cwd || 'Temporary folder');
    if (isAgent) {
      add('Profile home', config.home || 'Temporary folder');
      add('Sign-in method', config.auth_method);
    }
    add('Variables', Object.keys(config.env || {}).join(', '));
    if (config.kind === 'local') add('Tool', config.name);
  } else if (localModel) {
    add('Model check', localEndpoint(config.port, '/models'));
    if (!checking) add('Prompts', localEndpoint(config.port, '/chat/completions'));
    add('Credential', config.api_key ? 'Local API key supplied' : 'None');
  } else if (!isAgent) {
    add('URL', config.url);
    if (config.modern) add('Protocol', 'MCP 2026-07-28');
    add('Credential', config.oauth ? 'Browser sign-in' : config.token ? 'Bearer token supplied' : 'None');
  }
  if (isAgent && !checking && config.kind !== 'a2a') {
    add('Default model', config.model || 'Agent default');
    add('Models allowed', config.models.map(id => /[",]/.test(id) ? JSON.stringify(id) : id).join(', '));
    add('Output token cap', config.max_output_tokens);
  }
  if (config.import_resources || config.import_prompts) {
    add('List on connect', ['Tools', config.import_resources && 'resources', config.import_prompts && 'prompts'].filter(Boolean).join(', '));
  }
  add('Timeout', (checking ? Math.min(config.timeout, 30) : config.timeout ?? 60) + ' seconds');
  const nodes = [details];
  if (isAgent && config.kind === 'a2a') return [...nodes, ...remoteReview(config, checking, add)];
  if (provider && !localModel && !['acp', 'docker_acp'].includes(config.kind)) {
    return [...nodes, ...apiReview(provider, config, checking, add)];
  }
  if (config.kind === 'docker_acp') {
    nodes.push(el('p', 'Use a trusted Docker engine and image. The agent runs as a non-root user with a read-only image and a temporary home. No network, host folders, credentials or shared tools.', 'alert-warning'));
    nodes.push(el('p', checking ? 'This opens one container to check models without a prompt. Hitch removes it afterwards.'
      : 'Saving keeps this profile private. Each task starts a new container.', 'field-hint'));
    return nodes;
  }
  if (localModel) {
    nodes.push(el('p', 'Check that you trust the service listening on this port. A local server can forward prompts to other services.', 'alert-warning'));
    nodes.push(el('p', checking
      ? 'Hitch will request the model list with the local key if supplied. No prompt is sent. This profile stays unsaved.'
      : 'Saving keeps this profile private. Choose which apps can send requests in App access. This profile cannot use shared tools.', 'field-hint'));
    return nodes;
  }
  if (config.kind === 'local') {
    add('Description', config.description);
    const schema = el('details', undefined, 'tool-schema');
    schema.append(el('summary', 'Input schema'), el('pre', JSON.stringify(config.input_schema, null, 2)));
    nodes.push(schema);
  }
  if (local) nodes.push(el('p', (config.kind === 'stdio' ? 'Hitch will start this program now. ' : '') +
    'This program runs with your user permissions. Even with a temporary home, it can access local files, tools and saved logins in the system keychain. Check the identity and trust the program before sharing.', 'alert-warning'));
  if (checking) {
    nodes.push(el('p', 'Hitch will open an ACP session. The agent may contact its provider and use the selected sign-in method. Hitch sends no prompt or tools and leaves this profile unsaved and private.', 'field-hint'));
    return nodes;
  }
  if (isAgent) nodes.push(el('p', 'Tasks may send data to the provider and incur charges. Check spending limits on the account before sharing this profile.', 'alert-warning'));
  if (config.kind === 'http') nodes.push(el('p', config.oauth
    ? 'Hitch will check this server and its advertised sign-in provider. You can review the permissions before signing in.'
    : 'Hitch will contact this server now and send the supplied token, if any. Verify the address before connecting.', 'alert-warning'));
  if (config.public_only) nodes.push(el('p', 'Only connect if you trust this public HTTPS destination.', 'field-hint'));
  if (config.modern) {
    const shop = new URL(config.url).hostname === 'mcp.shop.com';
    nodes.push(el('p', shop
      ? 'Only public product and location lookups are available from Shop. No purchase tools are shared.'
      : 'Some servers also send selected arguments in HTTP headers. Those tools require review every time.', 'field-hint'));
  }
  nodes.push(el('p', 'You choose which apps can use this connection in App access.', 'field-hint'));
  return nodes;
}

// Prefill only visible, editable fields. Sign-in, launch and saving still
// require the ordinary review. Never carry a draft over to another preset.
function initialFields(values) {
  const fields = {};
  const line = value => typeof value === 'string' && !/[\r\n\0]/.test(value);
  for (const key of ['command', 'url', 'label']) {
    if (line(values?.[key])) fields[key] = values[key];
  }
  if (Array.isArray(values?.args) && values.args.every(line)) fields.args = values.args;
  if (Number.isInteger(values?.timeout)) fields.timeout = values.timeout;
  if (values?.publicOnly === true) fields.publicOnly = true;
  if (values?.oauth === true) fields.oauth = true;
  if (values?.modern === true) fields.modern = true;
  if (values?.registeredClient === true) fields.registeredClient = true;
  if (line(values?.scopes) && values.scopes.length <= 2048) fields.scopes = values.scopes;
  if (Array.isArray(values?.envKeys) && values.envKeys.length <= 64 &&
      values.envKeys.every(name => line(name) && /^[A-Za-z_][A-Za-z0-9_]{0,127}$/.test(name))) {
    fields.envKeys = Array.from(new Set(values.envKeys));
  }
  if (values?.fromDirectory === true) fields.fromDirectory = true;
  return fields;
}

export function connectionForm(ui, role, preset = '', prefill = {}) {
  const {state, ownerCall, askConfirm, refreshOwnerData, showNotice, closeSetup} = ui;
  const agent = role === 'agent';
  const types = agent ? {...agentTypes} : toolTypes;
  if (agent) {
    for (const provider of state.hitch.providers || []) {
      types[provider.kind] ??= {title:provider.name, kind:provider.kind};
    }
  }
  const form = el('form', undefined, 'stack settings-form');
  const picker = el('select');
  const groups = new Map();
  for (const [name, entry] of Object.entries(types)) {
    const title = agent && entry.program ? entry.title + ' via ACP' : entry.title;
    if (!agent) picker.add(new Option(title, name));
    else {
      const group = ['acp', 'docker_acp', 'a2a'].includes(entry.kind) ? 'Agents'
        : ['local_chat', 'ollama', 'lm_studio', 'vllm'].includes(entry.kind) ? 'Local models' : 'Model APIs';
      if (!groups.has(group)) {
        const element = el('optgroup');
        element.label = group;
        groups.set(group, element);
        picker.append(element);
      }
      groups.get(group).append(new Option(title, name));
    }
  }
  if (Object.hasOwn(types, preset)) picker.value = preset;
  const label = textInput({required:true, placeholder:agent ? 'e.g. Work reviewer' : 'e.g. Test browser', maxLength:80});
  let initial = picker.value === preset ? initialFields(prefill) : {};
  if (initial.publicOnly || initial.fromDirectory) picker.disabled = true;
  label.value = initial.label || '';
  const nameField = formField('Connection name', label, 'Choose a name that identifies this account or profile in your app.');
  const fields = el('div', undefined, 'stack');
  const error = el('div', undefined, 'alert-error');
  error.setAttribute('role', 'alert');
  const submit = el('button', 'Review connection', 'btn btn-primary');
  submit.type = 'submit';
  form.append(formField(agent ? 'Agent or provider' : 'Connection type', picker), nameField, fields, error, submit);
  let read;
  function render() {
    fields.replaceChildren();
    if (!submit.hasAttribute('aria-busy')) submit.disabled = false;
    error.hidden = true;
    const plugin = picker.value === 'plugin';
    nameField.hidden = plugin;
    label.disabled = plugin;
    if (agent) read = agentSettings(fields, types[picker.value], ui, submit, state.hitch.installed?.[picker.value], initial);
    else read = plugin ? pluginSettings(fields) : toolSettings(fields, picker.value, initial);
    initial = {};
  }
  picker.addEventListener('change', render);
  if (agent) {
    const options = el('section', undefined, 'agent-options');
    const header = el('div', undefined, 'row-between');
    const scan = el('button', 'Check again', 'inline-action');
    scan.type = 'button';
    scan.setAttribute('aria-label', 'Find installed agents again');
    header.append(el('strong', 'On this computer'), scan);
    const choices = el('div', undefined, 'row-wrap');
    const hint = el('p', '', 'field-hint');
    hint.setAttribute('role', 'status');
    options.append(header, choices, hint);
    form.prepend(options);
    let suggested = !!initial.label;
    options.hidden = Object.keys(initial).length > 0;
    label.addEventListener('input', () => { suggested = false; });
    // Choosing a shortcut replaces only the untouched launch form. A scan
    // that finishes after the user starts typing must never reset their work.
    fields.addEventListener('input', () => { options.hidden = true; });
    fields.addEventListener('click', event => {
      if (event.target.closest('button')) options.hidden = true;
    });
    picker.addEventListener('change', () => {
      if (suggested) label.value = '';
      suggested = false;
      options.hidden = false;
    });
    function draw() {
      choices.replaceChildren();
      for (const [key, type] of Object.entries(types)) {
        if (!type.program || !state.hitch.installed?.[key]) continue;
        const use = el('button', undefined, 'btn btn-secondary btn-sm');
        use.type = 'button';
        use.setAttribute('aria-label', 'Prefill ' + type.title);
        use.append(makeIcon('/ui/assets/' + type.icon + '.svg'), el('span', type.title));
        use.addEventListener('click', () => {
          if (submit.disabled || options.hidden) return;
          picker.value = key;
          render();
          if (!label.value.trim()) {
            label.value = type.title;
            suggested = true;
          }
          fields.querySelector('.detected-path button')?.click();
          const login = fields.querySelector('.agent-login');
          login.open = true;
          login.parentElement.prepend(login);
          label.focus();
        });
        choices.append(use);
      }
      hint.textContent = choices.childElementCount
        ? 'Select an agent to fill in the launch settings. You’ll review them before anything runs.'
        : 'No supported ACP adapters found. Use a custom path below or choose an API provider.';
    }
    scan.addEventListener('click', async () => {
      const done = setBusy(scan, true, 'Looking…');
      try {
        const installed = await ownerCall('agent_paths');
        if (!form.isConnected) return;
        state.hitch.installed = installed;
        draw();
        if (!options.hidden && !submit.disabled) render();
      } catch {
        hint.textContent = 'Could not check for agents. Try again or enter the launch settings below.';
      } finally { done(); }
    });
    draw();
  }
  form.addEventListener('invalid', event => {
    const parent = event.target.closest('details');
    if (parent) parent.open = true;
  }, true);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    error.hidden = true;
    const restore = setBusy(submit, true, 'Reviewing…');
    try {
      const payload = picker.value === 'plugin' ? read() : {label:label.value.trim(), [agent ? 'profile' : 'config']:read()};
      if (!payload.label) throw new Error('Enter a connection name.');
      const login = !agent && picker.value === 'http' && payload.config.oauth;
      if (!login && payload.config?.oauth) throw new Error('Choose MCP over HTTP to sign in with OAuth.');
      const confirmed = await askConfirm({
        title: agent ? 'Add this agent profile?' : 'Connect this tool source?',
        bodyNodes: review(payload.label, agent ? payload.profile : payload.config, agent, false,
          agent && state.hitch.providers?.find(p => p.kind === payload.profile.kind)),
        confirmText: agent ? 'Add profile' : login ? 'Check provider' : 'Connect source'
      });
      if (!confirmed || !form.isConnected) return;
      submit.textContent = agent ? 'Saving…' : 'Checking tools…';
      const result = login
        ? await (await import('./tool-login.js')).signInTool(ui, form, submit, payload)
        : await ownerCall('add_' + role, {...payload, confirm:true});
      if (!result) return;
      const count = result.count ?? result.tools?.length ?? 0;
      if (form.isConnected) closeSetup();
      await refreshOwnerData();
      const unit = payload.config?.import_resources || payload.config?.import_prompts ? 'item' : 'tool';
      showNotice(agent ? 'Added ' + payload.label + '. Check the connection, then choose an app in App access.'
        : 'Connected ' + payload.label + ' with ' + count + ' ' + unit + (count === 1 ? '.' : 's.') +
          ' Choose what to share in App access.', 'success');
    } catch (err) {
      if (!form.isConnected) return;
      error.textContent = err.message || 'Could not add this connection. Check the settings and try again.';
      error.hidden = false;
      error.scrollIntoView({block:'nearest'});
    } finally { restore(); }
  });
  render();
  return form;
}
