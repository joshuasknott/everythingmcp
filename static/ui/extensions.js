import {el, formField, setBusy} from './dom.js';

const entry = (value='', type='text') => Object.assign(el('input'),
  {value, type, autocomplete:'off', required:true, spellcheck:false, maxLength:4096});

export function openExtension(ui, initial = {}) {
  const root = el('div', undefined, 'stack extension-dialog');
  const pick = el('form', undefined, 'stack');
  const kind = el('select');
  kind.add(new Option('Skill instructions · SKILL.md', 'skill'));
  kind.add(new Option('MCP desktop extension · .mcpb', 'bundle'));
  kind.value = initial.kind || 'skill';
  const path = entry(initial.path);
  const inspect = el('button', 'Inspect file', 'btn btn-secondary');
  inspect.type = 'submit';
  const hint = el('p', undefined, 'field-hint');
  const message = el('p', undefined, 'alert-error');
  message.setAttribute('role','alert');
  const details = el('div');
  const clear = () => {
    message.hidden = true;
    details.replaceChildren();
    hint.textContent = kind.value === 'skill'
      ? 'Hitch saves the reviewed instructions. Files nearby and scripts stay out of reach.'
      : 'Hitch checks the manifest without launching code. Keep the file in place after installation.';
  };
  clear();
  pick.addEventListener('input', clear);
  pick.append(formField('File type',kind), formField('Absolute file path',path), hint, inspect);
  root.append(pick,message,details);
  function error(err) {
    message.textContent = err.message;
    message.hidden = false;
    message.scrollIntoView({block:'nearest'});
  }

  function render(file, info) {
    const skill = file.kind === 'skill';
    const form = el('form', undefined, 'stack');
    const label = entry((initial.label || info.name).slice(0,80));
    label.maxLength = 80;
    const digest = el('code', info.digest, 'extension-hash');
    const summary = el('div', undefined, 'snippet-box');
    summary.append(el('strong', info.name + (skill ? '' : ' · ' + info.version)), el('p',info.description,'field-hint'));
    const executable = entry(info.runtime || '');
    const values = [];
    if (skill) {
      summary.append(el('pre', info.instructions, 'skill-text'));
    } else {
      summary.append(el('span', info.author + ' · ' + info.language + ' · ' + info.count + ' entries', 'field-hint'),
        el('code', info.entry, 'extension-hash'), el('code',JSON.stringify(info.args),'extension-hash'));
      if (info.environment.length) summary.append(el('p','Environment · ' + info.environment.join(', '),'field-hint'));
    }
    summary.append(el('span', 'SHA-256', 'field-hint'), digest);
    form.append(summary, formField('Connection name',label));
    if (!skill) {
      if (info.language !== 'binary') {
        form.append(formField('Runtime executable',executable,'Use a trusted, installed ' + info.language + ' executable with any required dependencies.'));
      }
      for (const item of info.fields) {
        const input = entry('',item.sensitive ? 'password' : 'text');
        input.required = item.required;
        form.append(formField(item.label,input,'Extension setting · ' + item.key));
        values.push([item.key,input]);
      }
    }
    const warning = el('p', skill
      ? 'Skills are reference material. Review the text before sharing it with any app or agent.'
      : 'Extensions run code with your operating system permissions and can access files and the network. Confirm the publisher and digest independently.',
      skill ? 'alert-info' : 'alert-warning');
    const install = el('button',skill ? 'Add skill' : 'Review launch','btn btn-primary');
    install.type = 'submit';
    form.append(warning,install);

    form.addEventListener('submit',async event => {
      event.preventDefault();
      const name = label.value.trim();
      if (!name || install.disabled) return label.focus();
      const runtime = executable.value.trim();
      const bodyNodes = [el('strong',name), el('code',file.path,'extension-hash'),digest.cloneNode(true)];
      if (!skill) bodyNodes.push(el('code',[runtime,info.entry,...info.args].filter(Boolean).join(' '),'extension-hash'));
      bodyNodes.push(warning.cloneNode(true),el('p','This connection starts private. Choose app access separately.','field-hint'));
      if (!await ui.askConfirm({title:skill ? 'Save these instructions?' : 'Run this extension?',bodyNodes,
          confirmText:skill ? 'Save skill' : 'Launch and inspect'}) || !form.isConnected) return;
      const done = setBusy(install,true,skill ? 'Saving…' : 'Discovering tools…');
      message.hidden = true;
      const settings = Object.fromEntries(values.map(([key,input]) => [key,input.value]));
      for (const [,input] of values) if (input.type === 'password') input.value = '';
      try {
        await ui.ownerCall('extension_install',{...file, label:name, runtime, settings, digest:info.digest});
        if (form.isConnected) ui.closeSetup();
        await ui.refreshOwnerData();
        ui.setTab('tools');
        ui.showNotice(name + ' is private. Share it in App access.','success');
      } catch (err) {
        if (form.isConnected) error(err);
      } finally { done(); }
    });
    details.replaceChildren(form);
    summary.scrollIntoView({block:'nearest'});
  }
  pick.addEventListener('submit', async event => {
    event.preventDefault();
    if (inspect.disabled) return;
    clear();
    const done = setBusy(inspect,true,'Checking…');
    const file = {kind:kind.value, path:path.value.trim(),confirm:true};
    try {
      const info = await ui.ownerCall('extension_inspect',file);
      if (initial.digest && initial.digest !== info.digest) throw new Error('The contents differ from the transferred file. Choose the original, or add this as a new connection separately.');
      if (pick.isConnected && file.kind===kind.value && file.path===path.value.trim()) render(file,info);
    } catch (err) {
      if (pick.isConnected) error(err);
    } finally {done();}
  });
  ui.showSetup('Add from a file',root);
}
