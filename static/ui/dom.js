/* Render provider content as text. Only local artwork is loaded here. */
export const byId = id => document.getElementById(id);

export function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function makeIcon(src, sizeClass) {
  const img = el('img', undefined, sizeClass);
  img.src = src;
  img.alt = '';
  return img;
}

export function sourceLink(value, className) {
  if (typeof value !== 'string') return null;
  let url;
  try { url = new URL(value); } catch { return null; }
  if (url.protocol !== 'https:' || url.username || url.password) return null;
  const link = el('a', 'Open source', className);
  Object.assign(link, {href:url.href, target:'_blank', rel:'noopener noreferrer', title:url.host});
  return link;
}

const icons = {
  overview: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  accounts: 'M14 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM2 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1M18 4a4 4 0 0 1 0 7m1 4a6 6 0 0 1 3 5',
  agents: 'M9 4q0 8 7 8-7 0-7 8 0-8-7-8 7 0 7-8ZM18 2q0 4 4 4-4 0-4 4 0-4-4-4 4 0 4-4ZM18 16v5m-2.5-2.5h5',
  tools: 'M13 3v4a2.5 2.5 0 1 1-5 0V3H3v6a3 3 0 1 1 0 6v6h6a3 3 0 1 1 6 0h6v-6a3 3 0 1 1 0-6V3z',
  access: 'M12 2 3 6v5q0 7 9 11 9-4 9-11V6L12 2ZM8 12l3 3 5-6',
  activity: 'M2 12h5l3-9 4 18 3-9h5',
  inbox: 'M2 13 6 4h12l4 9v6a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1ZM2 13h6l1 3h6l1-3h6',
  find: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  plug: 'M7 3v5m10-5v5M5 8h14v3a7 7 0 1 1-14 0ZM12 18v4',
  copy: 'M8 8h13v13H8zM4 16H3V3h13v1',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3M12 14v3',
  unlock: 'M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0M12 14v3',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  moon: 'M21 14A9.2 9.2 0 0 1 10 3a9 9 0 1 0 11 11Z',
  add: 'M4 12h16M12 4v16',
  preview: 'M2 12q4-7 10-7t10 7q-4 7-10 7T2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  laptop: 'M4 17V5h16v12M2 18h20l-2 2H4z',
  server: 'M4 4h16v6H4zM4 14h16v6H4zM7 7h1m-1 10h1',
  approved: 'M4 12l5 5L20 6',
  browser: 'M3 4h18v16H3zM3 9h18M6 6.5h.2m2.8 0h.2M9 14l2 2 4-4',
  cloud: 'M7 18h11a4 4 0 0 0 .2-8 6.5 6.5 0 0 0-12.6-.6A4.45 4.45 0 0 0 7 18Z',
  import: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  link: 'M9 14a5 5 0 0 1 1-6l4-4a5 5 0 0 1 7 7l-3 3m-3-4a5 5 0 0 1-1 6l-4 4a5 5 0 0 1-7-7l3-3',
  code: 'M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
  adjust: 'M3 7h6m4 0h8M3 17h10m4 0h4M13 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z',
  note: 'M5 3h9l5 5v13H5zM14 3v5h5M9 12h6m-6 4h6',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5m0-9v.5'
};

export function glyph(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.classList.add('glyph');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', icons[name] || icons.info);
  svg.append(path);
  return svg;
}

export function formatDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

// Searches can overlap when an account filter changes. Only the newest
// request owns the button, and the first call holds its idle label.
const busyButtons = new WeakMap();

export function setBusy(btn, busy, busyLabel) {
  if (!btn) return () => {};
  const original = busyButtons.get(btn)?.original || {content: [...btn.childNodes], disabled: btn.disabled};
  const request = {original};
  busyButtons.set(btn, request);
  btn.disabled = busy;
  btn.setAttribute('aria-busy', String(busy));
  if (busy && busyLabel) btn.textContent = busyLabel;
  return () => {
    if (busyButtons.get(btn) !== request) return;
    busyButtons.delete(btn);
    btn.disabled = original.disabled;
    btn.removeAttribute('aria-busy');
    if (busyLabel) btn.replaceChildren(...original.content);
  };
}

let hintId = 0;
export function formField(label, control, hint) {
  const field = el('label', undefined, 'field');
  control.setAttribute('aria-label', label);
  field.append(el('span', label), control);
  if (hint) {
    const note = el('small', hint, 'field-hint');
    note.id = 'hint-' + ++hintId;
    control.setAttribute('aria-describedby', note.id);
    field.append(note);
  }
  return field;
}

export const asList = value => Array.isArray(value) ? value : JSON.parse(value || '[]');
export const asObject = value => typeof value === 'string' ? JSON.parse(value || '{}') : value || {};
