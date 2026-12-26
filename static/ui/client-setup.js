import {el, glyph} from './dom.js';
export {openClientImport} from './client-import.js';

if (typeof document !== 'undefined') {
  const style = el('link');
  style.rel = 'stylesheet';
  style.href = '/ui/client-setup.css';
  document.head.append(style);
}

const instructions = {
  copilot: 'Use Copilot Global on the computer running the harness. VS Code and Copilot CLI share this setting. Use MCP: List Servers to check access.',
  vscode: 'Use this profile file for the older Local harness only. For new GitHub Copilot sessions use VS Code · Copilot.',
  windsurf: 'In Windsurf, check Cascade’s MCP settings and refresh. If this version has no OAuth support, use the stdio launcher.',
  zed: 'In Zed, open the Agent panel and check the MCP server status. Finish sign-in if prompted.',
  jetbrains: 'In JetBrains Air, open Settings → AI → Air → MCP Servers, reload and check the server. This setting can be shared with compatible Air agents.',
  junie: 'Use /mcp in Junie CLI to verify the connection. This user file is for Junie only.',
  opencode: 'Check /mcps in OpenCode and select the server to sign in. The example uses the v2 layout. Hitch preserves existing v1 settings.',
  gemini: 'Use /mcp list in Gemini CLI. If sign-in is required, run /mcp auth hitch and approve the requested permissions.',
  claude_desktop: 'Use the local developer configuration on Windows or macOS. Quit and reopen Claude Desktop after sign-in.'
};

export function clientSnippets(endpoint) {
  const local = /^http:\/\/127\.0\.0\.1:\d+\/mcp$/.test(endpoint);
  const hosted = /^https:\/\//.test(endpoint);
  const remote = {url:endpoint};
  const http = {type:'http', ...remote};
  const mcp = entry => ({mcpServers:{hitch:entry}});
  const item = (name, data, note, icon = 'brand') => ({
    name, code: data ? JSON.stringify(data, null, 2) : '', note, icon:'/ui/assets/' + icon + '.svg'
  });
  const stdio = mcp({command:'hitch', args:['stdio', '--endpoint', endpoint, '--profile', 'my-app']});
  const setup = 'Use the absolute path to HitchCLI or the hitch command. Pick a unique profile for this app. Run hitch stdio --endpoint ' +
    endpoint + ' --profile my-app --login first. Without a system vault, omit --profile and supply a scoped HITCH_CLIENT_TOKEN through private launch settings.';
  const remoteNote = hosted ? 'Use this HTTPS endpoint with OAuth. Confirm the server identity and requested access during sign-in.'
    : 'A hosted client cannot reach this local address. Use a separately configured HTTPS Hitch deployment with OAuth. Keep the local owner interface private.';
  return {
    copilot:item('VS Code · Copilot', mcp(http), instructions.copilot, 'github-copilot'),
    vscode:item('VS Code · Local', {servers:{hitch:http}}, instructions.vscode),
    windsurf:item('Windsurf', mcp({serverUrl:endpoint}), instructions.windsurf),
    zed:item('Zed', {context_servers:{hitch:remote}}, instructions.zed),
    jetbrains:item('JetBrains Air', mcp(remote), instructions.jetbrains),
    junie:item('JetBrains Junie', mcp(remote), instructions.junie),
    jetbrains_ide:item('JetBrains AI Assistant', mcp(remote), 'In the IDE, use Settings → Tools → AI Assistant → Model Context Protocol. Add the JSON entry, apply and check the connection.'),
    claude_desktop:item('Claude Desktop', local ? stdio : null, instructions.claude_desktop + ' ' +
      (local ? setup : 'For a remote connection, choose Claude on the web.'), 'claude'),
    opencode:item('OpenCode', {mcp:{servers:{hitch:{type:'remote', ...remote}}}}, instructions.opencode),
    gemini:item('Gemini CLI', mcp({httpUrl:endpoint}), instructions.gemini),
    ...(local ? {stdio:item('Other stdio apps', stdio, setup)} : {}),
    chatgpt:item('ChatGPT', null, 'In a supported workspace, enable developer mode and create a custom MCP app. ' + remoteNote, 'codex'),
    claude_web:item('Claude on the web', null, 'Add a custom connector in Claude settings if your plan and workspace allow it. ' + remoteNote, 'claude')
  };
}

export function clientPicker(picker) {
  const filter = el('input', undefined, 'client-filter');
  Object.assign(filter, {type:'search', autocomplete:'off', placeholder:'Find an app or editor'});
  filter.setAttribute('aria-label', 'Find an app or editor');
  const empty = el('p', 'No matching apps. Try “HTTP” or “stdio”.', 'field-hint');
  empty.hidden = true;
  const applications = [...picker.querySelectorAll('[data-client]')];
  const aliases = {copilot:'github cli vscode', vscode:'vscode', gemini:'google', chatgpt:'openai',
    jetbrains_ide:'intellij pycharm webstorm', claude_desktop:'anthropic', claude_web:'anthropic'};
  picker.dataset.local = String(location.protocol === 'http:');
  for (const button of applications) {
    const id = button.dataset.client;
    const icon = button.querySelector('img[src="/ui/assets/brand.svg"]');
    const symbol = ['gemini', 'junie', 'opencode'].includes(id) ? 'agents'
      : id === 'stdio' ? 'server' : id === 'generic' ? 'plug' : 'laptop';
    if (icon) icon.replaceWith(glyph(symbol));
    const description = {chatgpt:'Hosted app', claude_web:'Hosted app',
      jetbrains_ide:'IDE settings', stdio:'Local launcher'}[id];
    if (description) button.querySelector('small').textContent = description;
  }
  filter.addEventListener('input', () => {
    for (const button of applications) {
      const text = button.textContent + ' ' + (aliases[button.dataset.client] || '');
      button.hidden = !text.toLowerCase().includes(filter.value.toLowerCase().trim());
    }
    empty.hidden = applications.some(button => !button.hidden);
    picker.scrollTop = 0;
  });
  picker.prepend(filter, empty);
  requestAnimationFrame(() => {
    const selected = picker.querySelector('[aria-pressed=true]');
    if (selected?.isConnected) selected.scrollIntoView({block:'nearest'});
  });
}

// A file on disk, an endpoint in that file and consent to use it are different
// facts. No login state is inferred from a process, filename or app label.
export function clientHint(client) {
  if (client.signedIn) return 'Sign-in complete';
  if (client.receipt?.duplicate) return 'Multiple entries';
  if (client.receipt?.disabled) return 'Endpoint disabled';
  if (client.receipt) return 'Endpoint saved';
  if (client.checked) return 'Needs endpoint';
  if (client.installed) return 'App found';
  return client.settings ? 'Settings found' : client.automatic ? 'Add to settings' : 'Manual setup';
}

function afterSetup(client, snippet) {
  const {receipt} = client;
  const server = ['hitch', 'everythingmcp'].includes(receipt.server) ? receipt.server : '';
  snippet.code = '';
  if (receipt.duplicate) {
    snippet.note = 'Review the entries for this endpoint in your app’s MCP settings. They may have different permissions. Keep the one you intend to use, then select Check setup.';
  } else if (receipt.disabled) {
    snippet.note = 'This server is disabled. Hitch left the setting unchanged. Review it in your app before signing in.';
  } else if (!server) {
    snippet.note = 'This endpoint already has a custom name. Choose that server in the app’s MCP settings. Its name and permissions are unchanged.';
  } else if (client.signedIn) {
    snippet.note = 'Refresh your MCP connection or restart ' + client.name + '. Ask “Which connections can I use through Hitch?”';
  } else if (receipt.stdio) {
    snippet.note = 'Sign in once to choose what this app can access. Restart ' + client.name +
      ' to load the local launcher. A new sign-in creates a separate grant. Revoke unused grants in App access.';
  } else if (receipt.manual) {
    snippet.note = 'Your Codex settings require manual review. Check the existing authentication and permissions for ' + server + ' before signing in.';
  } else if (client.id === 'codex' || client.id === 'devin') {
    snippet.code = client.id + ' mcp login ' + server + (client.id === 'codex' ? ' --oauth-client-registration dcr' : '');
    snippet.note = receipt.login
      ? 'Use the button above or run this command in a terminal. Skip this step if already signed in.'
      : 'Use this command if sign-in is required. Review the app and permissions in the browser, then refresh the MCP connection.';
  } else if (client.id === 'claude') {
    snippet.note = 'Open /mcp in Claude Code and select ' + server + '. Sign in if requested.';
  } else if (instructions[client.id]) {
    snippet.note = instructions[client.id];
  } else {
    snippet.note = 'Open ' + client.name + ' and select ' + server + ' in MCP settings. Sign in if requested.';
  }
}

export function clientSetup(client, snippet, {endpoint, ownerCall, askConfirm, redraw, close}) {
  const {id, name, file, receipt, busy} = client;
  const group = el('div', undefined, 'client-actions');
  const actions = el('div', undefined, 'row-wrap');
  const status = el('p', '', 'field-hint');
  status.setAttribute('role', 'status');
  status.tabIndex = -1;
  group.append(status, actions);

  const request = {client:id, confirm:true};
  async function run(kind) {
    if (client.busy) return;
    if (kind === 'configure' && !await askConfirm({
      title: 'Configure ' + name + '?',
      bodyNodes: [el('p', 'Add ' + (client.stdio ? 'the local Hitch stdio launcher for ' : '') + endpoint +
        ' to your user settings in ' + file + '. Existing entries stay in place. Choose accounts, agents and tools during sign-in.'),
        ...(client.automatic ? [el('p', instructions[id], 'field-hint')] : [])],
      confirmText: 'Add endpoint'
    })) return;
    if (kind === 'stdio' && !await askConfirm({
      title: 'Sign in for ' + name + '?',
      bodyNodes: [el('p', 'Choose access for this launcher in your browser. Hitch saves its tokens in the operating system credential store. The app configuration contains no token.'),
        el('p', 'This creates a new grant. Revoke any previous grant you no longer need in App access.', 'field-hint')],
      confirmText: 'Open sign-in'
    })) return;
    if (kind === 'login' && !await askConfirm({
      title: 'Open Codex sign-in?',
      bodyNodes: [
        el('p', 'Run this installed program to authorize Codex for ' + endpoint + '.'),
        el('pre', receipt.login[0] + '\n' + receipt.login.slice(1).join(' ')),
        el('p', 'Continue only if you trust this program. Codex will open your browser to request access. Check the app, callback and permissions before approving.', 'alert-warning')
      ],
      confirmText: 'Open sign-in'
    })) return;
    if (!group.isConnected) return;
    client.error = '';
    client.busy = kind;
    redraw();
    try {
      if (kind === 'stdio') {
        await ownerCall('client_transfer', {...request, action:'stdio_login'});
        client.signedIn = true;
      } else if (kind === 'login') {
        await ownerCall('login_client', {...request, login:receipt.login});
        client.signedIn = true;
      } else {
        const configure = kind === 'configure';
        const result = await ownerCall(configure ? 'configure_client' : 'check_client', request);
        client.checked = true;
        client.signedIn = false;
        client.receipt = result.result === 'missing' ? null : result;
        // Look up sign-in availability only after an explicit check or save.
        if (configure && id === 'codex') {
          const checked = await ownerCall('check_client', request);
          if (checked.result === 'missing') client.receipt = null;
          else client.receipt = {...checked, result:result.result};
        }
      }
    } catch (error) {
      if (kind !== 'login' && kind !== 'stdio') client.receipt = null;
      client.checked = false;
      client.error = error.message || 'Could not check this app. Retry or use manual setup.';
    } finally {
      client.busy = '';
      redraw(true);
    }
  }

  function button(title, action, primary = false) {
    const btn = el('button', title, 'btn ' + (primary ? 'btn-primary' : 'btn-secondary'));
    btn.type = 'button';
    btn.addEventListener('click', action);
    actions.append(btn);
  }
  if (receipt) afterSetup(client, snippet);
  if (busy) {
    status.textContent = ['login','stdio'].includes(busy) ? 'Finish sign-in in your browser. Return here after choosing what to share.'
      : busy === 'configure' ? 'Adding endpoint…' : 'Checking settings…';
    return group;
  }
  if (receipt) {
    status.className = receipt.duplicate || receipt.disabled ? 'alert-warning' : 'alert-success';
    status.textContent = receipt.duplicate ? name + ' has multiple entries for this endpoint.'
      : client.signedIn ? (id === 'codex' ? 'Codex' : name) + ' sign-in completed.' : name + ' ' + receipt.result + '.';
    if (receipt.login && !client.signedIn) button('Sign in with Codex', () => run('login'), true);
    if (receipt.stdio && !client.signedIn) button('Sign in for ' + name, () => run('stdio'), true);
    button('Done', close, (!receipt.login && !receipt.stdio) || client.signedIn);
  } else {
    status.textContent = (client.checked ? 'Hitch is missing from ' : 'Check or add this endpoint in ') + file + '.';
    button('Configure ' + name, () => run('configure'), true);
  }
  button('Check setup', () => run('check'));
  if (client.error) {
    status.className = 'alert-error';
    status.textContent = client.error;
  }
  return group;
}
