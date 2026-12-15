import { el } from './dom.js';

// Keep the owner window open. The provider sees only the OAuth parameters,
// never the owner token or the private handle used to poll this request.
export async function signInTool(ui, form, submit, payload) {
  const {ownerCall, askConfirm} = ui;
  const {oauth, ...config} = payload.config;
  const {secret, ...registration} = oauth;
  const disabled = Array.from(form.querySelectorAll('input,select')).filter(field => !field.disabled);
  const sections = Array.from(form.children).filter(field => !field.hidden);
  for (const field of disabled) field.disabled = true;
  submit.textContent = 'Checking sign-in…';
  const panel = el('div', undefined, 'stack');
  let intent;
  try {
    const meta = await ownerCall('inspect_tool_login', {label:payload.label, config, ...registration,
      confidential:Boolean(secret), confirm:true});
    intent = {id:meta.id, confirm:true};
    if (!form.isConnected) return;
    const details = el('dl', undefined, 'proposal-meta consent-meta');
    const data = {
      'Connection':payload.label, 'MCP server':config.url, 'Resource':meta.resource === config.url ? '' : meta.resource,
      'Issuer':meta.issuer, 'Token endpoint':meta.token_url,
      'Scopes':meta.scope || 'Provider defaults',
      'Sign-in':meta.authorize, 'Registration':meta.registration,
      'Client ID':meta.client_id, 'Credential':secret ? 'Registered client secret' : '',
      'Callback':meta.redirect
    };
    for (const [label, value] of Object.entries(data)) {
      if (value) details.append(el('dt',label),el('dd',value));
    }
    const approve = await askConfirm({title:'Review tool sign-in', bodyNodes:[
      el('p',(secret ? 'Hitch will send your client secret to the token endpoint below. ' : '') +
        'Account write limits don’t apply to tools. Check the provider and scopes.', 'alert-warning'),
      details,
      el('p',(meta.registration ? 'Hitch will register a desktop client. ' : '') +
        'Hitch encrypts tokens locally. New tools are private until you share them.', 'field-hint')
    ],confirmText:'Continue'});
    if (!approve || !form.isConnected) return;
    const {url} = await ownerCall('start_tool_login',{...intent, secret});
    if (!form.isConnected) return;
    const link = el('a','Open provider sign-in','btn btn-primary');
    Object.assign(link, {href:url, target:'_blank', rel:'noopener noreferrer'});
    const stop = el('button','Cancel sign-in','btn btn-secondary');
    stop.type = 'button';
    const info = el('p','Sign in using the new tab. Leave this window open while Hitch checks the result.','field-hint');
    info.setAttribute('role','status');
    let cancelled = false;
    stop.addEventListener('click', () => {
      cancelled = true;
      stop.disabled = true;
      info.textContent = 'Cancelling sign-in…';
      link.removeAttribute('href');
    });
    panel.append(el('h3',payload.label),el('p',meta.issuer,'field-hint'),info,link,stop);
    for (const section of sections) section.hidden = true;
    form.append(panel);
    link.focus();
    panel.scrollIntoView({block:'nearest'});
    while (form.isConnected) {
      const status = await ownerCall(cancelled ? 'cancel_tool_login' : 'tool_login_status',intent);
      if (status.done) {
        intent = null;
        if (status.cancelled) return;
        if (!status.ok) throw new Error(status.message);
        return status;
      }
      if (status.finishing) {
        cancelled = false;
        stop.hidden = link.hidden = true;
        info.textContent = 'The provider replied. Hitch is checking the tool list…';
      }
      await new Promise(resolve => setTimeout(resolve, 1600));
    }
  } finally {
    if (intent) await ownerCall('cancel_tool_login', intent).catch(() => {});
    panel.remove();
    for (const section of sections) section.hidden = false;
    for (const field of disabled) field.disabled = false;
  }
}
