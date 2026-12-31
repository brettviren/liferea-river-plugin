// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// The river: one stream of items, in expanded or list view.

import {$, attempt, get, h, longDate, post, shortDate} from './util.js';
import {setRead, settle, state} from './state.js';
import {linkify, safeUrl, sanitize, setLink, videoFrame, videoPlayer} from './sanitize.js';

const PAGE = {expanded: 20, list: 50};
const LOOKAHEAD = 2000;       // px of loaded items to keep below the window
const LINE = 12;              // the current item is the one this far below the top

const scroller = $('scroll');

export const river = {
  options: null,              // see open()
  entries: [],                // [{item, el, open, keepUnread, body}]
  current: -1,
  maxId: 0,                   // newest item that existed when the stream was loaded
  next: null,                 // where the next page starts, null at the end
};

let seen = new Set();
let generation = 0;           // tells answers for a previous stream apart
let loading = false;
let settledTop = 0;           // where the program, not the user, scrolled to
const expanded = () => river.options?.view === 'expanded';

/**
 * Show a stream.
 * @param options {name, title, link, view, show, order, query, onShowAll}
 */
export async function open(options) {
  close();
  river.options = options;
  const mine = generation;
  document.body.classList.toggle('list-view', !expanded());
  const link = safeUrl(options.link);
  const heading = h(link ? 'a' : 'span', {}, options.title, link && h('span', {class: 'go'}, ' »'));
  if (link) setLink(heading, link);
  $('heading').replaceChildren(heading);
  await settle();             // or items just read would show up as new
  if (mine === generation) await loadMore();
}

export function close() {
  generation++;
  loading = false;
  Object.assign(river, {options: null, entries: [], current: -1, maxId: 0, next: null});
  seen = new Set();
  $('entries').replaceChildren();
  $('filler').replaceChildren();
  $('heading').replaceChildren();
  scrollTo(0);
}

async function loadMore() {
  if (loading || !river.options) return;
  loading = true;
  const mine = generation;
  const {name, show, order, query, view} = river.options;
  const first = !river.entries.length && river.next === null;
  const request = {stream: name, show, order, limit: PAGE[view]};
  if (query) request.q = query;
  if (river.next) request.after = river.next;
  const page = await attempt(() => get('stream', request));
  if (mine !== generation) return;
  loading = false;
  if (!page) return;
  if (first) river.maxId = page.max_id;
  river.next = page.next;
  // The same story can be in several feeds. Reading one copy reads them all.
  const fresh = page.items.filter(item => !seen.has(item.key) && seen.add(item.key));
  const added = fresh.map(item => buildEntry(item));
  river.entries.push(...added);
  $('entries').append(...added.map(entry => entry.el));
  showEnd();
  if (!added.length && river.next) await loadMore(); else fill();
}

/** Load ahead of the reader. */
function fill() {
  if (!river.next || loading) return;
  const below = $('filler').offsetTop - scroller.scrollTop - scroller.clientHeight;
  if (below < LOOKAHEAD || river.current > river.entries.length - 5) loadMore();
}

function showEnd() {
  const {title, show, query, onShowAll} = river.options;
  let message = [];
  if (!river.entries.length && !river.next) {
    message = query ? ['No items match your search.']
      : show === 'new' ? [`“${title}” has no new items. `, h('button', {onclick: onShowAll}, 'Show all items')]
        : [`“${title}” has no items.`];
  } else if (!river.next) {
    message = ['You have reached the end.'];
  }
  $('filler').replaceChildren(h('p', {}, message));
}

// Entries

const feedOf = item => state.nodes.get(item.feed);

function sourceLink(item) {
  return h('a', {class: 'source', href: `#node/${item.feed}`}, feedOf(item)?.title ?? 'Unknown feed');
}

function titleLink(item) {
  const title = item.title || '(title unknown)';
  const link = safeUrl(item.link);
  if (!link) return h('span', {}, title);
  const a = h('a', {}, title, h('span', {class: 'go'}, ' »'));
  setLink(a, link);
  return a;
}

function buildEntry(item) {
  const entry = {item, open: false, keepUnread: false, body: null};
  const star = () => h('button', {
    class: 'star', title: 'Star (s)', 'aria-label': 'Star', onclick: event => { event.stopPropagation(); toggleStar(entry); },
  });
  const link = safeUrl(item.link);
  const out = link && h('a', {class: 'out', title: 'Open the original (v)', 'aria-label': 'Open the original',
                              onclick: event => event.stopPropagation()}, '↗');
  if (out) setLink(out, link);
  entry.row = h('div', {class: 'line', onclick: () => toggleOpen(entry)},
    star(),
    h('span', {class: 'line-source'}, feedOf(item)?.title ?? ''),
    h('span', {class: 'line-text'}, h('b', {}, item.title || '(title unknown)'),
      item.snippet && h('span', {class: 'snippet'}, ` – ${item.snippet}`)),
    h('time', {title: longDate(item.date)}, shortDate(item.date)), out);
  entry.star = star;
  entry.el = h('article', {class: 'entry', data: {id: item.id}, onclick: () => clicked(entry)}, entry.row);
  if (expanded()) buildBody(entry);
  show(entry);
  return entry;
}

function buildBody(entry) {
  const {item} = entry;
  entry.keep = h('input', {type: 'checkbox', onchange: () => keepUnread(entry, entry.keep.checked)});
  entry.starLabel = h('button', {class: 'star-label', onclick: () => toggleStar(entry)});
  const mail = `mailto:?subject=${encodeURIComponent(item.title)}&body=${encodeURIComponent(item.link ?? '')}`;
  entry.body = h('div', {class: 'card'},
    h('time', {}, longDate(item.date)),
    h('h2', {}, titleLink(item)),
    h('p', {class: 'by'}, 'from ', sourceLink(item), item.author && ` by ${item.author}`),
    h('div', {class: 'content'}, content(item)),
    h('footer', {}, entry.star(), entry.starLabel,
      h('label', {title: 'Keep unread (m)'}, entry.keep, ' Keep unread'),
      item.link && h('a', {class: 'mail', href: mail, title: 'Email (e)'}, 'Email')));
  entry.el.append(entry.body);
}

function content(item) {
  const parts = [];
  const player = videoPlayer(item.link);
  if (player) {
    const button = h('button', {class: 'player', 'aria-label': 'Play video'},
      item.thumb && h('img', {src: item.thumb, alt: '', loading: 'lazy'}), h('span', {class: 'play'}, '▶'));
    button.addEventListener('click', () => button.replaceWith(videoFrame(player, true)));
    parts.push(button);
  }
  const body = sanitize(item.html, item.link ?? feedOf(item)?.url);
  const hasImage = body.querySelector('img');
  if (item.thumb && !player && !hasImage) parts.push(h('p', {}, h('img', {src: item.thumb, alt: '', loading: 'lazy'})));
  parts.push(body);
  if (item.text) parts.push(h('div', {class: 'plain'}, linkify(item.text)));
  for (const {url, mime} of item.media) parts.push(attachment(url, mime, hasImage));
  return parts;
}

function attachment(url, mime, hasImage) {
  const kind = mime.split('/')[0];
  if (kind === 'image' && hasImage) return null;    // almost always a copy
  const name = decodeURIComponentSafe(new URL(url).pathname.split('/').pop()) || url;
  const link = h('a', {}, name);
  setLink(link, url);
  return h('div', {class: 'attachment'},
    kind === 'image' ? h('img', {src: url, alt: '', loading: 'lazy'})
      : kind === 'audio' ? h('audio', {src: url, controls: true, preload: 'none'})
        : kind === 'video' ? h('video', {src: url, controls: true, preload: 'none'}) : null,
    kind !== 'image' && h('p', {}, link, mime && ` (${mime})`));
}

function decodeURIComponentSafe(text) {
  try { return decodeURIComponent(text); } catch { return text; }
}

/** Bring an entry's appearance in line with its state. */
function show(entry) {
  const {item, el} = entry;
  el.classList.toggle('read', item.read);
  el.classList.toggle('starred', item.starred);
  el.classList.toggle('open', expanded() || entry.open);
  el.classList.toggle('current', river.entries[river.current] === entry);
  if (entry.body) {
    entry.starLabel.textContent = item.starred ? 'Remove star' : 'Add star';
    entry.keep.checked = entry.keepUnread;
  }
}

// Read state

function autoRead(entry) {
  if (!entry.keepUnread) setRead(entry.item, true);
  show(entry);
}

function keepUnread(entry, keep) {
  entry.keepUnread = keep;
  setRead(entry.item, !keep);
  show(entry);
}

export function toggleRead() {
  const entry = river.entries[river.current];
  if (entry) keepUnread(entry, entry.item.read);
}

export async function toggleStar(entry = river.entries[river.current]) {
  if (!entry) return;
  const starred = entry.item.starred = !entry.item.starred;
  show(entry);
  const saved = await attempt(() => post('star', {id: entry.item.id, starred}, true));
  if (!saved && entry.item.starred === starred) {
    entry.item.starred = !starred;
    show(entry);
  }
}

// Moving about

function scrollTo(top) {
  scroller.scrollTop = top;
  settledTop = scroller.scrollTop;
}

const topOf = entry => entry.el.offsetTop - (expanded() ? 6 : 0);

function setCurrent(index) {
  const old = river.entries[river.current];
  river.current = index;
  if (old) show(old);
  if (river.entries[index]) show(river.entries[index]);
}

function closeEntry(entry) {
  if (!entry?.open) return;
  entry.open = false;
  entry.body.remove();        // also stops anything playing
  entry.body = null;
  show(entry);
}

/** Make an entry current. In list view `openIt` also opens it. */
function go(index, openIt) {
  const entry = river.entries[index];
  if (!entry) return;
  const previous = river.entries[river.current];
  setCurrent(index);
  if (expanded()) {
    autoRead(entry);
    scrollTo(topOf(entry));
  } else if (openIt) {
    if (previous !== entry) closeEntry(previous);
    if (!entry.open) {
      entry.open = true;
      buildBody(entry);
    }
    autoRead(entry);
    scrollTo(topOf(entry));
  } else {
    entry.el.scrollIntoView({block: 'nearest'});
    settledTop = scroller.scrollTop;
  }
  fill();
}

/** j and k (`openIt`), or n and p. */
export function step(by, openIt = true) {
  const {entries, current} = river;
  if (by > 0 && current === entries.length - 1) {
    fill();
    return;
  }
  if (by < 0 && current <= 0) {
    if (entries.length) scrollTo(0);
    return;
  }
  go(current + by, openIt);
}

/** Space: page through a long item, then go on to the next one. */
export function page(by) {
  const entry = river.entries[river.current];
  const isOpen = entry && (expanded() || entry.open);
  if (isOpen) {
    const top = topOf(entry) - scroller.scrollTop;
    const bottom = top + entry.el.offsetHeight - scroller.clientHeight;
    if (by > 0 ? bottom > 1 : top < -1) {
      const distance = scroller.clientHeight * 0.9;
      // Stopping at the end of the item keeps the next one from becoming current.
      scrollTo(scroller.scrollTop + (by > 0 ? Math.min(distance, Math.max(bottom, 0) + 20)
                                            : Math.max(-distance, top)));
      return;
    }
  }
  step(by);
}

export function toggleOpen(entry = river.entries[river.current]) {
  if (!entry || expanded()) return;
  if (entry.open) closeEntry(entry); else go(river.entries.indexOf(entry), true);
}

function clicked(entry) {
  if (!expanded()) return;
  const index = river.entries.indexOf(entry);
  if (index !== river.current) {
    setCurrent(index);
    autoRead(entry);
  }
}

export function openOriginal() {
  const entry = river.entries[river.current];
  const link = safeUrl(entry?.item.link);
  if (link) window.open(link, '_blank', 'noopener,noreferrer');
  if (entry) autoRead(entry);
}

export function email() {
  river.entries[river.current]?.body?.querySelector('.mail')?.click();
}

function scrolled() {
  if (!river.entries.length) return;
  fill();
  // Not the user's doing: going to an item has marked it already.
  if (!expanded() || Math.abs(scroller.scrollTop - settledTop) <= 1) return;
  settledTop = -10;
  const line = scroller.scrollTop + LINE;
  const {entries} = river;
  let index = Math.max(river.current, 0);
  while (index + 1 < entries.length && entries[index + 1].el.offsetTop <= line) index++;
  while (index >= 0 && entries[index]?.el.offsetTop > line) index--;
  if (index < 0) {             // at the heading, above the first item
    if (river.current < 0) return;
    index = 0;
  }
  if (index === river.current) return;
  const from = river.current;
  setCurrent(index);
  if (state.prefs.scrollTracking) {
    // A fast scroll can pass several items between two events.
    for (let i = from + 1; i <= index; i++) autoRead(entries[i]);
  }
}

let frame = null;
scroller.addEventListener('scroll', () => {
  frame ??= requestAnimationFrame(() => { frame = null; scrolled(); });
}, {passive: true});
addEventListener('resize', () => fill());
