import {el} from './dom.js';

// A file on disk, an endpoint in that file and consent to use it are different
// facts. No login state is inferred from a process, filename or app label.
export function clientHint(client) {
  if (client.signedIn) return 'Sign-in complete';
  if (client.receipt?.disabled) return 'Endpoint disabled';
  if (client.receipt) return 'Endpoint saved';
  if (client.checked) return 'Needs endpoint';
  if (client.installed) return 'App found';
  return client.settings ? 'Settings found' : 'Manual setup';
}

function afterSetup(client, snippet) {
  const {receipt} = client;
  const server = ['hitch', 'everythingmcp'].includes(receipt.server) ? receipt.server : '';
  snippet.code = '';
  if (receipt.disabled) {
    snippet.note = 'This server is disabled. Hitch left the setting unchanged. Review it in your app before signing in.';
  } else if (!server) {
    snippet.note = 'This endpoint already has a custom name. Choose that server in the app’s MCP settings. Its name and permissions are unchanged.';
  } else if (client.signedIn) {
    snippet.note = 'Refresh your MCP connection or start a new Codex chat. Ask “Which connections can I use through Hitch?”';
  } else if (receipt.manual) {
    snippet.note = 'Your Codex settings require manual review. Check the existing authentication and permissions for ' + server + ' before signing in.';
  } else if (client.id === 'codex' || client.id === 'devin') {
    snippet.code = client.id + ' mcp login ' + server + (client.id === 'codex' ? ' --oauth-client-registration dcr' : '');
    snippet.note = receipt.login
      ? 'Use the button above or run this command in a terminal. Skip this step if already signed in.'
      : 'Use this command if sign-in is required. Review the app and permissions in the browser, then refresh the MCP connection.';
  } else if (client.id === 'claude') {
    snippet.note = 'Open /mcp in Claude Code and select ' + server + '. Sign in if requested.';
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
      bodyNodes: [el('p', 'Add ' + endpoint + ' to your user settings in ' + file + '. Existing entries stay in place. Choose accounts, agents and tools during sign-in.')],
      confirmText: 'Add endpoint'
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
      if (kind === 'login') {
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
      if (kind !== 'login') client.receipt = null;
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
    status.textContent = busy === 'login' ? 'Finish sign-in in your browser. Return here after choosing what to share.'
      : busy === 'configure' ? 'Adding endpoint…' : 'Checking settings…';
    return group;
  }
  if (receipt) {
    status.className = receipt.disabled ? 'alert-warning' : 'alert-success';
    status.textContent = client.signedIn ? 'Codex sign-in completed.' : name + ' ' + receipt.result + '.';
    if (receipt.login && !client.signedIn) button('Sign in with Codex', () => run('login'), true);
    button('Done', close, !receipt.login || client.signedIn);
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
