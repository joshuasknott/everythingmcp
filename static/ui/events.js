import {el, formField, setBusy, glyph} from './dom.js';

if (typeof document !== 'undefined') {
  const css = el('link');
  css.rel = 'stylesheet';
  css.href = '/ui/events.css';
  document.head.append(css);
}

const periods = [[1,'1 hour'], [24,'1 day'], [168,'7 days'], [720,'30 days']];
const when = seconds => new Date(seconds * 1000).toLocaleString(undefined,
  {dateStyle:'medium', timeStyle:'short'});

function button(title, action, kind = 'secondary') {
  const control = el('button', title, 'btn btn-' + kind);
  control.type = 'button';
  control.addEventListener('click', action);
  return control;
}

function input(value, maxLength) {
  return Object.assign(el('input'), {value, maxLength, autocomplete:'off', spellcheck:false});
}

function connectionDetails(info, includeURL = true) {
  const guide = el('details', undefined, 'accordion-details');
  const body = el('div', undefined, 'stack');
  if (includeURL) {
    const url = input(info.url, 2048);
    url.readOnly = true;
    url.addEventListener('focus', () => url.select());
    body.append(formField('Local delivery URL', url));
  }
  const headers = el('pre', [
    'Content-Type: application/json',
    'X-Hitch-Timestamp: <Unix seconds>',
    'X-Hitch-Signature: v1=<lowercase hex>'
  ].join('\n'));
  body.append(headers,
    el('p','Sign the exact UTF-8 bytes below with HMAC-SHA256 using the signing key as text. Replace the timestamp and body with the values sent. Use newline characters between lines, with no final newline.', 'field-hint'),
    el('pre','POST\n/events/' + info.id + '\n<Unix seconds>\n{"id":"order-123","title":"Order update","body":"Ready for review"}'),
    el('p','Use a unique event ID and a timestamp within five minutes. Optional source and HTTPS url fields are display text. Send directly from this computer. Proxies and browser requests are rejected.', 'field-hint'));
  guide.append(el('summary','Sender setup and signing format'), body);
  return guide;
}

function options(box, current = {}) {
  const periodsMenu = el('select');
  for (const [hours,title] of periods) periodsMenu.add(new Option(title, String(hours)));
  periodsMenu.value = String(current.hours || 24);
  const review = el('select');
  for (const [id,title] of [['off','Keep in inbox'], ['all','Flag every event'], ['match','Flag a matching phrase']]) {
    review.add(new Option(title, id));
  }
  review.value = current.review ? current.match ? 'match' : 'all' : 'off';
  const phrase = input(current.match || '', 100);
  const search = formField('Review phrase', phrase, 'Matches in the title or message, ignoring case.');
  const show = () => { search.hidden = review.value !== 'match'; };
  review.addEventListener('change', show);
  show();
  box.append(formField('Keep events for', periodsMenu, 'Up to 250 saved events per inbox.'),
    formField('On arrival', review, 'Flags appear in Overview for you to review. They do not start tasks or send data.'), search);
  return () => {
    if (review.value === 'match' && !phrase.value.trim()) throw new Error('Enter the phrase you want to flag.');
    return {hours:Number(periodsMenu.value), review:review.value !== 'off',
      match:review.value === 'match' ? phrase.value.trim() : ''};
  };
}

export function openEvents(ui, accountId = '') {
  const root = el('div', undefined, 'stack event-inbox');
  const panel = el('div', undefined, 'stack');
  const feedback = el('div', undefined, 'alert-error');
  feedback.hidden = true;
  feedback.setAttribute('role', 'alert');
  root.append(panel, feedback);
  ui.showSetup('Event inboxes', root);
  const call = (action, values = {}) => ui.ownerCall('events', {action, confirm:true, ...values});
  let busy = false;
  async function run(control, work) {
    if (busy) return;
    busy = true;
    feedback.hidden = true;
    const done = setBusy(control, true, control.tagName === 'SELECT' ? undefined : 'Working…');
    try {
      await work();
    } catch (error) {
      if (!root.isConnected) return;
      feedback.textContent = error.message || 'Could not update this inbox. Refresh and try again.';
      feedback.hidden = false;
      feedback.scrollIntoView({block:'nearest'});
    } finally {
      busy = false;
      done();
    }
  }
  const action = (title, work, kind) => {
    const control = button(title, () => run(control, work), kind);
    return control;
  };

  function focusTop() {
    panel.closest('#setup-body').scrollTop = 0;
    panel.querySelector('input,select,button,summary')?.focus({preventScroll:true});
  }

  function reveal(info, key) {
    const secret = input(key, 100);
    secret.type = 'password';
    secret.readOnly = true;
    const toggle = button('Show key', () => {
      secret.type = secret.type === 'password' ? 'text' : 'password';
      toggle.textContent = secret.type === 'password' ? 'Show key' : 'Hide key';
    });
    const status = el('span', undefined, 'field-hint');
    status.setAttribute('role','status');
    const copy = action('Copy key', async () => {
      status.textContent = '';
      try {
        await navigator.clipboard.writeText(secret.value);
        status.textContent = 'Copied';
      } catch {
        secret.type = 'text';
        toggle.textContent = 'Hide key';
        secret.focus();
        secret.select();
        throw new Error('Use your keyboard to copy the selected key.');
      }
    });
    const row = el('div', undefined, 'row-wrap');
    row.append(toggle, copy, status);
    const url = input(info.url, 2048);
    url.readOnly = true;
    url.addEventListener('focus', () => url.select());
    const finish = action('Finish setup', async () => {
      secret.value = '';
      await ui.refreshOwnerData();
      await load(info.id);
    }, 'primary');
    panel.replaceChildren(el('h3', info.label),
      el('p','Save this key now. Only the program sending events should have it. You can replace the key later, but Hitch will not display it again.', 'alert-warning'),
      formField('Local delivery URL', url), formField('Signing key', secret), row,
      connectionDetails(info, false), finish);
    focusTop();
  }

  function create(previous = '') {
    const name = input('', 80);
    name.required = true;
    name.placeholder = 'e.g. Test site alerts';
    panel.replaceChildren(el('p','Receive signed events from a program on this computer. Each inbox is a separate read-only account, private until you share it.'),
      formField('Inbox name', name));
    const read = options(panel);
    const save = action('Create inbox', async () => {
      if (!name.reportValidity()) return;
      const fields = {label:name.value.trim(), ...read()};
      if (!await ui.askConfirm({title:'Create a local inbox?', confirmText:'Create inbox',
        bodyNodes:[el('p', fields.label + ' · ' + periods.find(row => row[0] === fields.hours)[1] + ' retention'),
          el('p','Hitch will issue a key that can deliver events to this inbox. No one gains permission to read events or start tasks.')]}) ||
        !panel.contains(name)) return;
      const result = await call('create', fields);
      if (!root.isConnected) return;
      reveal({id:result.id, label:fields.label, url:location.origin + '/events/' + result.id}, result.key);
    }, 'primary');
    panel.append(save);
    if (previous) panel.append(action('Back to inbox', () => load(previous)));
    focusTop();
  }

  function controls(info) {
    const details = el('details', undefined, 'accordion-details');
    const form = el('div', undefined, 'stack');
    details.append(el('summary','Retention, sender access and removal'), form);
    const read = options(form, info);
    const save = action('Review changes', async () => {
      const settings = read();
      const lines = [el('p','Review flags apply to new events. A shorter retention period can immediately delete older messages. Increasing retention only affects new arrivals.')];
      if (!await ui.askConfirm({title:'Update ' + info.label + '?', bodyNodes:lines, confirmText:'Save settings'}) ||
          !root.isConnected) return;
      await call('settings', {id:info.id, ...settings});
      await refresh(info.id);
    });
    const group = el('div', undefined, 'row-wrap');
    function operation(id, label, prompt, danger = false) {
      const control = action(label, async () => {
        if (!await ui.askConfirm({title:label + '?', bodyNodes:[el('p', info.label), el('p', prompt)],
          confirmText:label, danger}) || !root.isConnected) return;
        const result = await call(id, {id:info.id});
        if (!root.isConnected) return;
        if (result.key) return reveal(info, result.key);
        await refresh(id === 'disconnect' ? '' : info.id);
      });
      control.classList.add('btn-sm');
      group.append(control);
    }
    operation('rotate', info.receiving ? 'Replace key' : 'Issue new key',
      'Only the new key will work. Replace the credential in your sending program.');
    if (info.receiving) operation('stop', 'Revoke sender',
      'Delivery stops immediately. Authorized readers can still access unexpired events.', true);
    if (info.count) operation('clear', 'Clear events',
      'Permanently remove all messages and review flags from this inbox. The sender and reader settings stay in place.', true);
    operation('disconnect', 'Disconnect inbox',
      'Remove this account, all saved events, the signing key and access to this inbox from all app grants.', true);
    form.append(save, group);
    return details;
  }

  async function page(info, host, flagged, before = null) {
    const result = await call('recent', {id:info.id, before, flagged});
    if (!root.isConnected) return;
    host.replaceChildren();
    for (const entry of result.entries) {
      const card = el('details', undefined, 'event-row');
      const title = el('summary');
      const text = el('div');
      text.append(el('strong', entry.title),
        el('p', [entry.source, when(entry.created)].filter(Boolean).join(' · '), 'field-hint'));
      title.append(text);
      if (entry.pending) title.append(el('span', 'Review', 'pill'));
      const body = el('div', undefined, 'stack');
      card.append(title, body);
      host.append(card);
      card.addEventListener('toggle', async () => {
        if (!card.open) {
          body.replaceChildren();
          return;
        }
        body.replaceChildren(el('p','Reading…', 'field-hint'));
        try {
          const fields = {id:info.id, event:entry.id};
          const message = await call('read', fields);
          if (!body.isConnected || !card.open) return;
          body.replaceChildren(el('p','Treat sender text as untrusted data.', 'field-hint'),
            el('pre', message.summary), el('p','Expires ' + when(entry.expires), 'field-hint'));
          if (message.url) body.append(el('code', message.url));
          if (entry.pending) body.append(action('Mark reviewed', async () => {
            await call('reviewed', fields);
            await refresh(info.id, flagged);
          }));
          card.scrollIntoView({block:'nearest'});
        } catch (error) {
          body.replaceChildren(el('p',error.message || 'Event unavailable.', 'alert-error'));
        }
      });
    }
    if (!result.entries.length) host.append(el('p',flagged
      ? 'No events left to review.' : 'No saved events. New deliveries appear here after you refresh.', 'field-hint'));
    const row = el('div', undefined, 'row-wrap');
    if (before) row.append(action('Newest', () => page(info, host, flagged)));
    if (result.next) row.append(action('Older events', () => page(info, host, flagged, result.next)));
    if (row.childElementCount) host.append(row);
  }

  async function refresh(id, flagged = false) {
    await ui.refreshOwnerData();
    await load(id, flagged);
  }

  async function load(id, flagged = false) {
    const {inboxes} = await call('list');
    if (!root.isConnected) return;
    if (!inboxes.length) return create();
    const info = inboxes.find(row => row.id === id) || inboxes.find(row => row.pending) || inboxes[0];
    const choice = el('select');
    for (const inbox of inboxes) choice.add(new Option(inbox.label + (inbox.pending ? ' · ' + inbox.pending + ' flagged' : ''), inbox.id));
    choice.value = info.id;
    choice.addEventListener('change', () => {
      const target = choice.value;
      choice.value = info.id;
      if (!busy) run(choice, () => load(target));
    });
    const header = el('div', undefined, 'row-between');
    const add = button('New inbox', () => { if (!busy) create(info.id); });
    const update = action('Refresh', () => load(info.id, flagged));
    const stats = el('p', (info.receiving ? 'Receiving' : 'Sender revoked') + ' · ' +
      info.count + ' saved · ' + info.pending + ' flagged', 'field-hint');
    const count = el('div', undefined, 'row-wrap');
    count.append(glyph('inbox'), stats);
    header.append(count, update, add);
    const filter = el('div', undefined, 'row-between');
    filter.append(el('h3', flagged ? 'Flagged events' : 'Recent events'));
    if (info.pending || flagged) {
      const toggle = action(flagged ? 'All events' : 'Flagged only', () => load(info.id, !flagged));
      toggle.classList.add('btn-sm');
      filter.append(toggle);
    }
    const messages = el('div', undefined, 'event-rows');
    // Publish rows and controls together. A refresh offered during the initial
    // recent request would be silently dropped by run's busy guard.
    await page(info, messages, flagged);
    if (!root.isConnected) return;
    panel.replaceChildren(formField('Event inbox', choice), header, connectionDetails(info),
      controls(info), filter, messages);
    focusTop();
  }

  const retry = action('Retry', () => load(accountId));
  panel.append(retry);
  run(retry, () => load(accountId));
}
