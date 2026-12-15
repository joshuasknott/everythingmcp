import { el, formField, setBusy, sourceLink } from './dom.js';

function input(value='', placeholder='', needed=true, type='text') {
  return Object.assign(el('input'), {type, value, placeholder, required:needed, autocomplete:'off', spellcheck:false});
}

function select(options, value) {
  const node = el('select');
  for (const [id,title] of options) node.add(new Option(title, id));
  if (value !== undefined) node.value = value;
  return node;
}

function submit(title) {
  const node = el('button',title,'btn btn-primary');
  node.type = 'submit';
  return node;
}

function alert() {
  const node = el('p',undefined,'alert-error');
  node.setAttribute('role','alert');
  node.hidden = true;
  return {
    node, hide:() => {node.hidden = true;},
    show(err) {
      node.textContent = err.message || String(err);
      node.hidden = false;
      node.scrollIntoView({block:'nearest'});
    }
  };
}

function buildFields(ui, container, method) {
  function addField() {
    const row = el('div',undefined,'api-parameter');
    const name = input('','issue_id');
    name.maxLength = 100;
    const place = select([['query','Query'],['path','Path'],['body','JSON body']]);
    const type = select(['string','integer','number','boolean'].map(v => [v,v]));
    const required = input('','',false,'checkbox');
    const remove = ui.actionButton('Remove',() => row.remove(),'btn btn-sm btn-ghost');
    const check = el('label',undefined,'api-check');
    check.append(required,el('span','Required'));
    row.append(formField('Field name',name),formField('Send in',place),formField('Type',type),check,remove);
    const update = () => {
      if (method.value==='GET' && place.value==='body') place.value='query';
      place.options[2].disabled = method.value==='GET';
      required.disabled = place.value==='path';
      if (required.disabled) required.checked = true;
    };
    row.refresh = update;
    row.spec = () => ({in:place.value,name:name.value.trim(),schema:{type:type.value},required:required.checked});
    place.addEventListener('change',update);
    update();
    container.append(row);
    name.focus();
  }
  method.addEventListener('change',() => {for (const row of container.children) row.refresh();});
  return {addField, getFields:() => [...container.children].map(row => row.spec())};
}

function operationForm(ui, root, analyze, initial) {
  const form = el('form',undefined,'stack');
  const method = select(['GET','POST','PATCH','PUT','DELETE'].map(v => [v,v]));
  const service = input(initial.base || '','https://api.example.com/v1');
  const path = input('','/issues/{issue_id}');
  const name = input('','lookup_issue');
  const title = input('','Look up an issue',false);
  const fields = el('div',undefined,'stack');
  const {addField,getFields} = buildFields(ui, fields, method);
  const controls = el('div',undefined,'api-route');
  controls.append(formField('Method',method),formField('Path',path));
  const head = el('div',undefined,'row-between');
  head.append(el('h3','Inputs'),ui.actionButton('Add field',addField));
  const error = alert();
  const review = submit('Review operation');
  form.addEventListener('input',error.hide);
  form.append(el('p','Choose the server and the inputs your app can send.','field-hint'),
    formField('API base URL',service),controls,formField('Tool name',name),formField('Description',title),head,
    el('p','Use a Path field for each {placeholder} and Query fields for filters.','field-hint'),
    fields,error.node, review);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    error.hide();
    const parameters = getFields();
    if (new Set(parameters.map(p => p.name)).size !== parameters.length) {
      error.show('Give each input a unique name.');
      return;
    }
    const body = parameters.filter(p => p.in === 'body');
    const op = {operationId:name.value.trim(),summary:title.value.trim(),parameters:parameters.filter(p => p.in!=='body')};
    if (body.length) {
      const schema = {type:'object',properties:Object.fromEntries(body.map(p => [p.name,p.schema])),
        required:body.filter(p => p.required).map(p => p.name)};
      op.requestBody = {required:true,content:{'application/json':{schema}}};
    }
    const spec = {openapi:'3.1.0',info:{title:title.value.trim() || op.operationId,version:'1.0.0'},
      servers:[{url:service.value.trim()}],paths:{[path.value.trim()]:{[method.value.toLowerCase()]:op}}};
    await analyze(JSON.stringify(spec), review, error, {preselect:true});
  });
  root.append(form);
}

function specForm(ui, root, analyze, initial) {
  const form = el('form',undefined,'stack');
  const area = Object.assign(el('textarea'), {rows:7,spellcheck:false,autocomplete:'off',required:true,maxLength:700000,
    placeholder:'openapi: 3.1.0\ninfo:\n  title: My API\npaths:\n  /issues:\n    get:\n      operationId: list_issues'});
  if (initial.document) area.value = initial.document;
  const file = Object.assign(el('input'),{type:'file',accept:'.json,.yaml,.yml,application/json,text/yaml'});
  const url = input(initial.url || '','https://api.example.com/openapi.json',false);
  const error = alert();
  form.addEventListener('input',error.hide);
  const remote = el('details',undefined,'accordion-details');
  const load = ui.actionButton('Fetch description',async button => {
    error.hide();
    const address = url.value.trim();
    if (!address) return url.focus();
    if (!await ui.askConfirm({title:'Fetch the API description?',confirmText:'Fetch without credentials',
        bodyNodes:[el('code',address,'extension-hash'),el('p','Hitch will send one GET request without any sign-in credentials. Only use a public URL.')]}) || !form.isConnected) return;
    const done = setBusy(button,true,'Fetching…');
    try {
      const result = await ui.ownerCall('api_load',{url:address,confirm:true});
      if (form.isConnected) area.value = result.document;
    } catch (err) {error.show(err);} finally {done();}
  });
  remote.append(el('summary','Read from a public URL'),formField('Description URL',url),load);
  remote.open = Boolean(initial.url);
  file.addEventListener('change', async () => {
    error.hide();
    const item = file.files[0];
    if (!item) return;
    if (item.size>700000) {
      file.value='';
      return error.show('Choose a document under 700 KB.');
    }
    try {
      const text = await item.text();
      if (item===file.files[0]) area.value=text;
    } catch (err) {error.show('Could not read the selected file.');}
  });
  const next = submit('Review operations');
  form.append(el('p','Choose an OpenAPI 3 description. Hitch reads only the document you provide. External references and example credentials stay unused.','field-hint'),
    formField('OpenAPI file',file), remote, formField('JSON or YAML',area),error.node,next);
  form.addEventListener('submit',event => {event.preventDefault(); analyze(area.value,next,error,{});});
  root.append(form);
}

const AUTH = [['none','No credentials'],['bearer','Bearer token'],['header','Key in a header'],
  ['basic','Basic · username and key'],['query','Key in the query string']];

function credentials(webhook, spec = {}) {
  const box = el('div',undefined,'stack api-auth');
  const telegram = spec.type==='telegram';
  const types = telegram ? [['telegram','Telegram bot token']] : AUTH.filter(([key]) => !webhook || !['basic','query'].includes(key));
  const type = select(types,spec.type || 'none');
  const key = input(spec.name || '','X-API-Key');
  const secret = input('','',false,'password');
  const keyField = formField('Key name',key);
  const privateField = formField('Credential',secret);
  const warning = el('p',undefined,'field-hint');
  function sync() {
    const kind = type.value;
    const needsName = ['header','query'].includes(kind);
    keyField.hidden = !needsName;
    key.required = needsName;
    privateField.hidden = kind==='none';
    secret.required = kind!=='none';
    secret.placeholder = kind==='basic' ? 'username:api-key' : 'Service credential';
    warning.hidden = kind==='none';
    warning.className = kind==='query' || telegram ? 'alert-warning' : 'field-hint';
    warning.textContent = kind==='query' || telegram
      ? 'This service receives the credential in its URL. Its own request logs may record the key.'
      : 'Use a dedicated, least-privileged credential. Hitch encrypts it locally. Expiring tokens require reconnection.';
  }
  type.addEventListener('change',() => {secret.value='';sync();});
  sync();
  box.append(formField('Authentication',type),keyField,privateField,warning);
  return {box,read:() => ({type:type.value,name:key.required ? key.value.trim() : '',token:secret.required ? secret.value.trim() : ''}),
    clear:() => {secret.value='';}};
}

function review(ui, report, text, options, back) {
  const webhook = Boolean(options.webhook);
  const form = el('form',undefined,'stack api-wizard');
  form.autocomplete = 'off';
  const label = input((options.label || report?.title || '').slice(0,80),webhook ? 'Release alerts' : 'Work');
  label.maxLength = 80;
  const supplied = report?.servers.find(s => /^https?:\/\//.test(s) && !s.includes('{'));
  const base = input(options.base || supplied || '',webhook ? 'https://hooks.example.com/…' : 'https://api.example.com/v1',true,webhook?'password':'text');
  form.append(formField('Connection name',label),formField(webhook?'Private webhook URL':'API base URL',base,
    webhook?'Use the full private path, without query parameters. Only the host appears in the review.':
    'Use a trusted public HTTPS service or HTTP on 127.0.0.1 with its port. Check this destination before you enter a key.'));
  const entries = [];
  const selectAll = el('div',undefined,'stack api-operations');
  if (webhook) form.append(el('p','Each delivery needs your approval in Activity. Review the exact JSON body before allowing a request.','alert-warning'));
  else {
    const head = el('div',undefined,'row-between');
    const count = el('small',undefined,'field-hint');
    head.append(el('h3','Operations'),count);
    const refresh = () => {count.textContent = entries.filter(v=>v.check.checked).length + ' selected';};
    if (report.operations.length>5) {
      const filter = input('','Find a path or operation',false,'search');
      filter.setAttribute('aria-label','Find an operation');
      filter.addEventListener('input',() => {
        for (const {row} of entries) row.hidden = !row.textContent.toLowerCase().includes(filter.value.trim().toLowerCase());
      });
      form.append(filter);
    }
    for (const op of report.operations) {
      const row = el('label',undefined,'check-tile api-operation');
      const check = input('','',false,'checkbox');
      check.checked = Boolean(options.preselect && report.operations.length===1);
      check.addEventListener('change',refresh);
      const description = el('span',undefined,'check-tile-text');
      const route = el('span',undefined,'api-path');
      route.append(el('span',op.method,'pill '+(op.method==='GET'?'pill-ok':'pill-warn')),el('code',op.path));
      description.append(el('strong',op.name),route);
      if (op.summary!==op.name) description.append(el('small',op.summary));
      const keys = Object.keys(op.schema.properties);
      if (keys.length) description.append(el('small','Inputs · '+keys.join(', ')));
      if (op.auth.length) description.append(el('small','Sign-in · '+op.auth.map(a => a.type+(a.name?' / '+a.name:'')).join(' or ')));
      if (op.method!=='GET') description.append(el('small','Owner review on every request'));
      row.append(check,description);
      selectAll.append(row);
      entries.push({op,check,row});
    }
    refresh();
    form.append(head,selectAll);
    if (report.skipped.length) {
      const skipped = el('details',undefined,'accordion-details');
      skipped.append(el('summary',report.skipped.length+' unsupported operation'+(report.skipped.length === 1 ? '' : 's')));
      for (const line of report.skipped) skipped.append(el('p',line.operation+' · '+line.reason, 'field-hint'));
      form.append(skipped);
    }
  }
  const auth = credentials(webhook,options.auth || report?.operations[0]?.auth[0] || {});
  const error = alert();
  form.addEventListener('input',error.hide);
  const actions = el('div',undefined,'row-between api-submit');
  const install = submit(webhook?'Review webhook':'Review connection');
  if (back) actions.append(ui.actionButton('Back',back));
  actions.append(install);
  const scroll=el('div',undefined,'stack api-scroll');
  scroll.append(...form.childNodes,auth.box,el('p','This starts private. No test request will run. Share individual operations in App access.','field-hint'),error.node);
  form.append(scroll,actions);

  form.addEventListener('submit',async event => {
    event.preventDefault();
    if (install.disabled) return;
    error.hide();
    const selected = entries.filter(v => v.check.checked).map(v => v.op);
    if (!webhook && (!selected.length || selected.length>64)) return error.show('Select between 1 and 64 operations.');
    let host;
    const destination = base.value.trim();
    try {
      const url = new URL(destination);
      if (url.username || url.password || url.search || url.hash || !['https:','http:'].includes(url.protocol)) throw new Error();
      host = url.host;
    } catch {
      return error.show('Check the URL. Remove credentials, the query and any fragment.');
    }
    const credential = auth.read();
    const nodes = [el('h3',label.value.trim()),el('code',webhook?host:destination,'extension-hash'),
      el('p','Authentication · '+credential.type+(credential.name?' / '+credential.name:''),'field-hint')];
    for (const op of selected) nodes.push(el('code',op.method+' '+op.path,'extension-hash'));
    nodes.push(el('p',webhook || selected.some(op=>op.method!=='GET') ?
      'Outbound webhooks and operations that can modify records will ask each time. Check whether any GET requests can also have side effects before sharing.' :
      'Confirm the service and its read operations before sharing any of them. Even a GET can send data to this server.', 'alert-warning'));
    if (!await ui.askConfirm({title:webhook?'Save webhook?':'Connect this API?',bodyNodes:nodes,
        confirmText:'Save privately'}) || !form.isConnected) return;
    const done = setBusy(install,true,'Connecting…');
    auth.clear();
    try {
      const request = {label:label.value.trim(),base:destination,auth:credential,confirm:true};
      if (!webhook) Object.assign(request,{document:text,digest:report.digest,selected:selected.map(v=>v.name)});
      await ui.ownerCall(webhook?'webhook_install':'api_install',request);
      if (form.isConnected) ui.closeSetup();
      await ui.refreshOwnerData();
      ui.setTab('tools');
      ui.showNotice(request.label+' is private. Choose which apps can use it in App access.','success');
    } catch (err) {
      if (form.isConnected) error.show(err);
    } finally {done();}
  });
  ui.showSetup(webhook?'Outgoing webhook':'Choose API operations',form);
}

export function openBuilder(ui, initial = {}) {
  if (initial.kind==='webhook') return review(ui,null,'',{...initial,webhook:true});
  const root = el('div',undefined,'stack api-wizard');
  const chooser = el('div',undefined,'api-switch');
  const mount = el('div');
  const title = 'Build a connector';
  const restore = () => ui.showSetup(title,root);
  async function analyze(text, button, error, options) {
    if (button.disabled) return;
    const done = setBusy(button,true,'Checking…');
    error.hide();
    try {
      const report = await ui.ownerCall('api_review',{document:text,confirm:true});
      if (button.isConnected) review(ui,report,text,options,restore);
    } catch (err) {
      if (button.isConnected) error.show(err);
    } finally {done();}
  }
  const tabs = [['build','One operation'],['spec','OpenAPI'],['webhook','Webhook']];
  function show(mode) {
    if (mode==='webhook') return review(ui,null,'',{webhook:true},restore);
    for (const button of chooser.children) button.setAttribute('aria-pressed',String(button.dataset.mode===mode));
    mount.replaceChildren();
    if (mode==='spec') specForm(ui,mount,analyze,initial);
    else operationForm(ui,mount,analyze,initial);
  }
  for (const [mode,label] of tabs) {
    const button = ui.actionButton(label,()=>show(mode),'btn btn-sm');
    button.dataset.mode=mode;
    chooser.append(button);
  }
  root.append(chooser,mount);
  show(initial.kind==='spec'||initial.document||initial.url?'spec':'build');
  restore();
}

export function openRecipe(ui, recipe) {
  const root = el('div',undefined,'stack api-wizard');
  const title = recipe.name;
  const back = () => ui.showSetup(title,root);
  const guide = sourceLink(recipe.docs);
  root.append(el('p',recipe.guide,'muted'));
  if (guide) {
    guide.textContent='Provider setup guide';
    root.append(guide);
  }
  const error = alert();
  const button = ui.actionButton('Choose operations',async target => {
    const done = setBusy(target,true,'Checking…');
    error.hide();
    try {
      const text = JSON.stringify(recipe.spec);
      const report = await ui.ownerCall('api_review',{document:text,confirm:true});
      if (root.isConnected) review(ui,report,text,{auth:recipe.auth,label:recipe.name},back);
    } catch (err) {error.show(err);} finally {done();}
  },'btn btn-primary');
  root.append(error.node,button);
  back();
}
