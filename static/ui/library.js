/* Search only the owner's local catalogue. Do not send a query, clipboard
 * contents or an endpoint to any provider as part of matching it. */
import {el, formField, glyph, makeIcon, sourceLink} from './dom.js';
import {connectionForm} from './connection-forms.js';
import {openBuilder, openRecipe} from './api-builder.js';
import {openEvents} from './events.js';
import {openPortable} from './portable.js';

const assets = new Set('gmail github gitlab outlook onedrive dropbox slack notion linear stripe teams figma claude codex devin antigravity'.split(' '));
const icons = {gdrive:'drive', gcalendar:'calendar', xai:'grok', anthropic:'claude', mscalendar:'outlook'};
const kinds = {accounts:'Account', agents:'Agent', tools:'Tool', custom:'Custom'};
const symbols = {
  'recipe-Playwright':'browser','recipe-Vercel':'cloud',url:'link',config:'import',
  stdio:'server',local:'laptop',builder:'adjust',openapi:'code',webhook:'activity',
  events:'inbox',mcp:'tools',agent:'agents','agent-skill':'note',file:'note',transfer:'import',
  'recipe-iCloud Calendar':'cloud','recipe-iCloud Contacts':'accounts','recipe-iCloud Mail':'inbox',
};
const aliases = {
  gmail:'Google mail email', outlook:'Microsoft mail email exchange', gdrive:'Google Drive files',
  github:'issues repositories pull requests', onedrive:'microsoft files', teams:'microsoft chat',
  imap:'email inbox', caldav:'calendar', carddav:'contacts', local_files:'text directory folder markdown',
  gcalendar:'calendar events', brightspace:'surreylearn university D2L', s3:'AWS bucket',
  openai:'ChatGPT model GPT', anthropic:'Anthropic API', a2a:'agent to agent remote',
  compatible:'custom endpoints API', claude:'Anthropic', codex:'OpenAI', antigravity:'Google',
  whatsapp:'bot templates', discord:'bot channel', zotero:'references research', gitlab:'issues',
  gdocs:'documents', gsheets:'spreadsheets', gslides:'presentation', mscalendar:'microsoft',
};
const normalize = value => value.toLocaleLowerCase().normalize('NFKD').replace(/[^a-z0-9\p{L}]+/gu,' ').trim();

function row(name, kind, subtitle, run, id='', hints='') {
  return {name, kind, subtitle, run, id, title:normalize(name),
    index:normalize([name, kinds[kind], subtitle, aliases[id] || '', hints].join(' '))};
}

function itemButton(ui, item) {
  const button = ui.actionButton('', item.run, 'library-result');
  button.dataset.key = item.id;
  button.dataset.kind = item.kind;
  button.setAttribute('aria-label',item.name);
  const icon = el('span', undefined, 'library-symbol');
  const asset = icons[item.id] || (assets.has(item.id) && item.id);
  if (asset) icon.append(makeIcon('/ui/assets/'+asset+'.svg'));
  else if (symbols[item.id] || item.kind==='custom') icon.append(glyph(symbols[item.id] || (item.id.includes('agent') ? 'agents' : 'tools')));
  else {
    const letters = item.name.split(/[^a-zA-Z0-9]+/).filter(Boolean);
    const label = letters.length > 1 ? letters[0].slice(0,1) + letters[1].slice(0,1) : (letters[0] || '?').slice(0,2);
    icon.textContent = label.toUpperCase();
  }
  const text = el('span', undefined, 'library-line');
  text.append(el('strong',item.name),el('small',item.subtitle));
  const arrow = el('span','›','library-arrow');
  arrow.setAttribute('aria-hidden','true');
  button.append(icon,text,arrow);
  return button;
}

function settings(ui, role, kind, initial = {}) {
  ui.showSetup(role==='source' ? 'Add tool or plugin' : 'Add agent or provider', connectionForm(ui,role,kind,initial));
}

function account(ui, initial) {
  ui.closeSetup();
  return ui.openAccount(initial);
}

function recipeSetup(ui, item, restore) {
  if (item.kind==='api') return openRecipe(ui,item);
  const form=el('form',undefined,'stack library-guide');
  form.autocomplete='off';
  const back=ui.actionButton('‹ All connections',restore,'inline-action');
  const where=el('div',undefined,'library-facts');
  const local=item.kind==='stdio';
  const alias=item.kind==='account';
  const route=alias ? 'Account' : local ? 'Local MCP server'
    : item.modern ? 'Public MCP server' : item.registeredClient ? 'MCP with your OAuth app' : 'Hosted MCP with OAuth';
  where.append(el('strong',route));
  if (item.url || item.package) where.append(el('code',item.url || item.package));
  form.append(back,where,el('p',item.guide));
  if (item.warning) form.append(el('p',item.warning,'alert-warning'));
  if (item.scopes) form.append(el('p','Requested scope · '+item.scopes,'field-hint'));
  const link=sourceLink(item.docs,'inline-action');
  if (link) {link.textContent='Provider information ↗'; form.append(link);}
  if (item.missing) {
    form.append(el('p',item.missing+' Reopen Add connection once it is available.','alert-warning'));
  } else {
    const input=el('input');
    if (item.field) {
      Object.assign(input,{type:item.kind==='http'?'url':'text',required:true,
        placeholder:item.example,autocomplete:'off',spellcheck:false,maxLength:2048});
      form.append(formField(item.field,input));
    }
    if (local) {
      form.append(el('p','The next screen shows the executable and arguments. After confirmation it can download dependencies and run code with your local permissions.','field-hint'));
    }
    const error=el('p',undefined,'alert-error');
    error.setAttribute('role','alert');
    error.hidden=true;
    input.addEventListener('input',()=>{error.hidden=true;});
    const next=el('button',alias ? 'Continue to account' : 'Review settings','btn btn-primary');
    next.type='submit';
    form.append(error,next);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const value=input.value.trim();
      function warn(text) {
        error.textContent=text;
        error.hidden=false;
        input.focus();
      }
      if (alias) return account(ui,{provider:item.provider, label:item.name, settings:item.settings});
      if (item.field) {
        if (!value || /[\r\n\0]/.test(value)) return warn('Enter one value.');
        if (item.kind==='http') {
          if (!/^https:\/\/[a-z0-9.-]+(?::[0-9]{1,5})?(?:\/[\w.~-]+)*\/mcp-server\/http\/?$/i.test(value)) {
            return warn('Paste the HTTPS server address ending in /mcp-server/http. Leave tokens out of the URL.');
          }
        } else if (item.field==='Absolute folder path') {
          if (!/^(?:\/(?!\/)|[a-zA-Z]:[\\/])/.test(value) || /^(?:\/|[a-zA-Z]:[\\/])$/.test(value)) {
            return warn('Use the full path of a specific local folder.');
          }
        } else if (!/^[a-zA-Z0-9_][\w.-]{0,119}$/.test(value)) {
          return warn('Enter the identifier on its own. Leave out spaces, flags and URLs.');
        }
      }
      const initial = {label:item.name, ...local
        ? {command:item.command,args:item.args.map(a=>a==='$input'?value:a),envKeys:item.envKeys,fromDirectory:true,timeout:120}
        : {url:item.url || value,publicOnly:true,oauth:item.oauth,scopes:item.scopes,
           registeredClient:item.registeredClient,modern:item.modern}};
      settings(ui,'source',item.kind,initial);
    });
  }
  ui.showSetup(item.name,form);
}

function catalogue(ui, providers, recipes, restore) {
  const custom = (name, note, id, run, hints='') => row(name,'custom',note,run,id,hints);
  const rows = [
    custom('MCP server URL','Connect over HTTP','url',()=>settings(ui,'source','http'),'hosted HTTPS streamable OAuth remote'),
    custom('Local MCP server','Start a program over stdio','stdio',()=>settings(ui,'source','stdio'),'executable npx uvx'),
    custom('Import from an app','Find local settings or paste a config','config',()=>ui.openClientImport(),'toml json mcpServers Codex Cursor Claude desktop'),
    custom('Build a connector','Set a method, URL and inputs','builder',()=>openBuilder(ui),'no code REST API builder HTTP visual'),
    custom('OpenAPI','Import a file, URL or pasted spec','openapi',()=>openBuilder(ui,{kind:'spec'}),'YAML JSON Swagger REST API'),
    custom('MCP Registry','Find published servers and plugins','mcp',()=>ui.openDirectory('mcp')),
    custom('ACP Registry','Find published agents','registry-agents',()=>ui.openDirectory('acp')),
    custom('Local command','Run a named JSON command','local',()=>settings(ui,'source','local'),'script CLI'),
    custom('Plugin manifest','Review a Hitch JSON manifest','plugin',()=>settings(ui,'source','plugin'),'import'),
    custom('Agent skill','Inspect a SKILL.md file','agent-skill',()=>ui.openLibrary({kind:'skill'}),'instructions skills'),
    custom('Desktop extension','Inspect a local MCP bundle','bundle',()=>ui.openLibrary({kind:'bundle'}),'MCPB DXT file'),
    custom('Event inbox','Receive signed local events','events',()=>openEvents(ui),'incoming inbound webhook trigger notification'),
    custom('Send a webhook','Review each outgoing POST','webhook',()=>openBuilder(ui,{kind:'webhook'}),'outbound JSON'),
    custom('Transfer setup','Import or export an encrypted file','transfer',()=>openPortable(ui),'backup restore .hitch portable')
  ];
  for (const p of providers) {
    const note = p.upstream ? 'Custom MCP' : p.source_account ? p.category :
      p.manual_only ? 'Manual setup' : p.configured ? 'Ready for sign-in' : 'Set up sign-in';
    rows.push(row(p.name,'accounts','Account · '+note,()=>account(ui,{provider:p.id}),p.id, p.category||''));
  }
  for (const [kind,name] of [['codex','Codex'],['claude','Claude Code'],['antigravity','Antigravity'],['devin','Devin']]) {
    rows.push(row(name,'agents','Agent · ACP',()=>settings(ui,'agent',kind),kind));
  }
  for (const provider of ui.state.hitch.providers || []) {
    const id=provider.kind;
    const local=['local_chat','ollama','lm_studio','vllm'].includes(id);
    const note=local?'Local model':id==='a2a'?'Remote agent':id.endsWith('acp')?'Agent · ACP':'Model API';
    rows.push(row(provider.name,'agents',note,()=>settings(ui,'agent',id),id));
  }
  for (const item of recipes) {
    if (item.kind==='account' && !providers.some(p=>p.id===item.provider)) continue;
    const via={http:'Hosted MCP',stdio:'Local MCP',api:'Bot API',account:'Account'}[item.kind];
    const id=item.name==='Figma'?'figma':'recipe-'+item.name;
    rows.push(row(item.name,item.kind==='account'?'accounts':'tools',via+' · '+item.group,()=>recipeSetup(ui,item,restore),id,
      [item.package,item.provider,item.url,item.oauth?'OAuth':''].filter(Boolean).join(' ')));
  }
  return rows;
}

function fileKind(text) {
  if (/^[{[]/.test(text) || /^(?:openapi|swagger|mcpServers)\s*[:=]/mi.test(text) || text.includes('\n')) {
    if (/(?:^|\n|[{,])\s*["']?(?:openapi|swagger)["']?\s*:/i.test(text)) return 'spec';
    return 'config';
  }
  return '';
}

function routes(ui, query) {
  const choices=[];
  const add = (name,note,id,run) => choices.push(row(name,'custom',note,run,id));
  if (/^https?:\/\//i.test(query)) {
    const result={choices,title:'Use this address'};
    let url;
    try {url=new URL(query);} catch {return {...result,error:'Enter a complete HTTP or HTTPS address.'};}
    const remote=url.protocol==='https:';
    if (url.username || url.password || /[?#\s\\]/.test(query)) {
      return {...result,error:'Remove credentials, spaces, query strings and fragments from the address. Enter credentials in the connection form.'};
    }
    if (!remote && !['127.0.0.1','[::1]'].includes(url.hostname)) {
      return {...result,error:'Use public HTTPS or a local address such as http://127.0.0.1:3000.'};
    }
    const mcp=()=>add('MCP server','Use streamable HTTP','url',()=>settings(ui,'source','http',{url:query}));
    const api=()=>add('OpenAPI document','Review the URL before loading it','openapi',()=>openBuilder(ui,{kind:'spec',url:query}));
    const spec=remote && /\.(?:json|ya?ml)$/i.test(url.pathname) && !url.pathname.includes('agent-card');
    if (spec) api();
    mcp();
    if (remote && !spec) api();
    if (remote) add('A2A agent','Check the remote agent card','agent',()=>settings(ui,'agent','a2a',{url:query}));
    if (remote || url.hostname==='127.0.0.1') {
      add('Build a connector','Use this API base URL','builder',()=>openBuilder(ui,{base:query}));
      add('Send a webhook','Review every POST','webhook',()=>openBuilder(ui,{kind:'webhook',base:query}));
    }
    return result;
  }
  const path=query.replace(/^"([^"]+)"$/,'$1');
  if (/^(?:[a-z]:[\\/]|\/(?!\/))/i.test(path)) {
    if (/[\\/]skill\.md$/i.test(path) || /\.(?:mcpb|dxt)$/i.test(path)) {
      const kind=/\.md$/i.test(path)?'skill':'bundle';
      add(kind==='skill'?'Agent skill':'Desktop extension','Review a local file','file',()=>ui.openLibrary({kind,path}));
    } else if (/\.(?:sqlite3?|db)$/i.test(path)) {
      add('SQLite','Select the table and columns','db',()=>account(ui,{provider:'sqlite',settings:{path}}));
    } else if (/\.(?:jsonc?|ya?ml|toml)$/i.test(path)) {
      add('Choose configuration file','Select your file again to read it','config',()=>ui.openClientImport());
      add('Choose OpenAPI file','Select your file again to read it','openapi',()=>openBuilder(ui,{kind:'spec'}));
    } else {
      add('Local files','Read supported text files in this folder','folder',()=>account(ui,{provider:'local_files',settings:{path}}));
      add('Local MCP server','Use this program over stdio','stdio',()=>settings(ui,'source','stdio',{command:path}));
      add('Local command','Set the JSON input for this program','local',()=>settings(ui,'source','local',{command:path}));
    }
    return {choices,title:'Use this local path'};
  }
  return null;
}

export async function openGallery(ui) {
  const root=el('div',undefined,'connection-library');
  const search=el('input');
  Object.assign(search,{type:'search',placeholder:'Service or URL',autocomplete:'off',spellcheck:false,maxLength:4096});
  search.setAttribute('aria-label','Find a service or paste a URL, configuration or path');
  const field=el('div',undefined,'library-input');
  field.append(glyph('find'),search);
  const file=el('input');
  Object.assign(file,{type:'file',accept:'.json,.jsonc,.toml,.yaml,.yml',hidden:true});
  const upload=ui.actionButton('Import file',()=>file.click(),'btn btn-secondary btn-sm');
  const bar=el('div',undefined,'library-search');
  bar.append(field,upload,file);
  const filters=el('div',undefined,'library-filters');
  filters.setAttribute('role','group');
  filters.setAttribute('aria-label','Connection type');
  const message=el('p',undefined,'alert-error');
  message.setAttribute('role','alert');
  message.hidden=true;
  const list=el('div',undefined,'library-results');
  const count=el('span','Reading local catalogue…');
  count.setAttribute('role','status');
  const footer=el('div',undefined,'library-footer');
  const privacy=el('span','Private until shared');
  privacy.prepend(glyph('lock'));
  footer.append(privacy,count);
  root.append(bar,filters,message,list,footer);
  const restore=()=>{
    const top=list.scrollTop;
    ui.showSetup('Add connection',root);
    list.scrollTop=top;
    search.focus({preventScroll:true});
  };
  restore();
  let all;
  let filter='all';
  function fail(text) {message.textContent=text; message.hidden=false;}
  function section(name, entries) {
    if (!entries.length) return;
    const heading=el('h3',name);
    const grid=el('div',undefined,'library-grid');
    for (const item of entries) grid.append(itemButton(ui,item));
    list.append(heading,grid);
  }
  function draw() {
    if (!all) return;
    for (const button of filters.children) button.setAttribute('aria-pressed',String(button.dataset.filter===filter));
    message.hidden=true;
    list.replaceChildren();
    list.scrollTop=0;
    const raw=search.value.trim();
    const route=routes(ui,raw);
    if (route) {
      if (route.error) fail(route.error);
      section(route.title,route.choices);
      count.textContent='No request sent';
      return;
    }
    const needle=normalize(raw);
    const words=needle.split(' ');
    const matches=all.filter(item=>{
      const toolImport=filter==='tools' && item.kind==='custom' && !['transfer','registry-agents'].includes(item.id);
      const agentImport=filter==='agents' && item.id==='registry-agents';
      return (filter==='all' || toolImport || agentImport || item.kind===filter) && words.every(w=>item.index.includes(w));
    });
    const score=item=>item.title===needle?0:item.title.startsWith(needle)?1:item.title.includes(needle)?2:3;
    matches.sort((a,b)=>score(a)-score(b) || a.name.localeCompare(b.name));
    count.textContent=matches.length+(matches.length===1?' option':' options');
    if (raw && !matches.length) {
      const text=filter==='all'?'No match in the local catalogue. Try a public registry or build a connector.':'No matches in this category.';
      list.append(el('p',text,'library-empty'));
      if (filter!=='all') {
        list.append(ui.actionButton('Search all categories',()=>{filter='all';draw();}));
      } else {
        section('Other ways to connect',[
          row('MCP Registry','custom','Review before searching',()=>ui.openDirectory('mcp',raw),'mcp'),
          row('ACP Registry','custom','Find a published agent',()=>ui.openDirectory('acp',raw),'registry-agents'),
          ...all.filter(item=>['builder','openapi'].includes(item.id))
        ]);
      }
    } else if (raw) {
      section('Results',matches);
    } else if (filter==='all') {
      const seen=new Set();
      const pick=ids=>ids.map(id=>all.find(item=>item.id===id)).filter(item=>{
        if (!item || seen.has(item.id)) return false;
        seen.add(item.id);
        return true;
      });
      section('Quick setup',pick(['gmail','github','outlook','gdrive','claude','codex','recipe-Playwright','recipe-Vercel']));
      section('Bring your own',pick(['url','config','builder','openapi','mcp','registry-agents']));
      section('All other connections',matches.filter(item=>!seen.has(item.id)));
    } else {
      section(({accounts:'Accounts',agents:'Agents and model providers',tools:'Tool setup guides',custom:'Custom connections and imports'})[filter],matches);
    }
  }
  for (const [key,title] of [['all','All'],['accounts','Accounts'],['agents','AI'],['tools','Tools'],['custom','Custom']]) {
    const button=ui.actionButton(title,()=>{filter=key;draw();},'library-filter');
    button.dataset.filter=key;
    filters.append(button);
  }

  function routeText(text, kind) {
    const spec=kind==='spec';
    if (new TextEncoder().encode(text).length>(spec?700000:250000)) {
      fail(spec?'Use a document up to 700 KB.':'Use a configuration up to 250 KB.');
      return;
    }
    search.value='';
    if (spec) openBuilder(ui,{kind:'spec',document:text});
    else ui.openClientImport(text);
  }
  file.addEventListener('change', async () => {
    const selected=file.files[0];
    file.value='';
    if (!selected) return;
    if (selected.size>700000) return fail('Choose a file up to 700 KB.');
    try {
      const text=await selected.text();
      if (!root.isConnected) return;
      if (!text.trim() || text.includes('\0')) return fail('Choose a non-empty text configuration or API document.');
      routeText(text,/\.ya?ml$/i.test(selected.name)?'spec':fileKind(text));
    } catch {fail('Unable to read this file. Choose a text configuration or API document.');}
  });
  search.addEventListener('paste', event=>{
    const text=event.clipboardData?.getData('text/plain')?.trim();
    if (!text) return;
    const kind=fileKind(text);
    if (kind) {
      event.preventDefault();
      routeText(text,kind);
    }
  });
  search.addEventListener('input',()=>{
    const text=search.value.trim();
    const type=fileKind(text);
    if (type && text.length>8 && /(?:[}\]]$|mcpServers\s*=)/.test(text)) return routeText(text,type);
    draw();
  });
  search.addEventListener('keydown',event=>{
    if (event.isComposing) return;
    const first=list.querySelector('button');
    if (event.key==='ArrowDown' && first) {event.preventDefault();first.focus();}
    if (event.key==='Enter' && first && search.value.trim()) {event.preventDefault();first.click();}
  });
  list.addEventListener('keydown',event=>{
    if (!['ArrowUp','ArrowDown'].includes(event.key)) return;
    const buttons=[...list.querySelectorAll('button')];
    const index=buttons.indexOf(event.target);
    if (index<0) return;
    event.preventDefault();
    const next=index+(event.key==='ArrowUp'?-1:1);
    if (next<0) search.focus();
    else buttons[next]?.focus();
  });
  try {
    const [accounts,library]=await Promise.all([
      ui.ownerCall('readiness',{}),ui.ownerCall('connection_library',{confirm:true})]);
    if (!root.isConnected) return;
    all=catalogue(ui,accounts.providers,library.recipes,restore);
    draw();
  } catch (err) {
    if (!root.isConnected) return;
    fail(err.message || 'Could not load your connection options.');
    count.textContent='';
    list.append(ui.actionButton('Try again',()=>openGallery(ui)));
  }
}
