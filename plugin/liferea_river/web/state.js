// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// The feed list, preferences and read state, kept in step with Liferea.

import {attempt, get, notice, post} from './util.js';

const FLUSH_DELAY = 700;
const RETRY_DELAY = 5000;

export const DEFAULTS = {
  startPage: 'home',          // or 'all'
  scrollTracking: true,       // mark items read as they are scrolled past
  confirmMarkAll: true,
  view: 'expanded',           // or 'list'
  show: 'new',                // or 'all'
  order: 'newest',            // or 'oldest'
  updatedOnly: false,         // hide subscriptions without unread items
  navHidden: false,
  zoom: 100,
  collapsed: {},              // {folder id: true or false}
  streams: {},                // {stream name: {view, show, order}}
};

export const state = {
  tree: null,
  nodes: new Map(),           // id -> node, each with a `parent`
  prefs: structuredClone(DEFAULTS),
};

const listeners = [];
/** Call `listener` whenever the feed list or a count has changed. */
export const onChange = listener => listeners.push(listener);
const changed = () => listeners.forEach(listener => listener());

export async function loadState() {
  const [prefs, tree] = await Promise.all([get('prefs'), get('tree')]);
  Object.assign(state.prefs, prefs);
  setTree(tree);
}

export function setPref(name, value) {
  state.prefs[name] = value;
  attempt(() => post('prefs', {[name]: value}, true));
}

/** Set one entry of a preference that is a map. */
export function setPrefEntry(name, key, value) {
  state.prefs[name][key] = value;
  attempt(() => post('prefs', {[name]: {[key]: value}}, true));
}

// Changes of read state are shown at once, but sent in batches. Until Liferea
// has confirmed them they are added to the counts it reported.

let queue = new Map();        // item id -> item; item.read is the wanted state
let sending = new Map();
let timer = null;
let epoch = 0;                // changes whenever a reported count may be outdated

export function setTree(tree) {
  state.tree = tree;
  state.nodes = new Map();
  const visit = (node, parent) => {
    node.parent = parent;
    state.nodes.set(node.id, node);
    node.children.forEach(child => visit(child, node));
  };
  visit(tree, null);
  epoch++;
  changed();
}

/** Unread items in a node, or in total. */
export function unread(node = state.tree) {
  if (!node) return 0;
  if (node.type === 'vfolder') return node.unread;
  if (node.children.length) {
    return node.children.reduce((sum, c) => c.type === 'vfolder' ? sum : sum + unread(c), 0);
  }
  let count = node.unread;
  for (const items of [queue, sending]) {
    for (const item of items.values()) {
      if (item.feed === node.id && !(items === sending && queue.has(item.id))) {
        count += Number(item.savedRead) - Number(item.read);
      }
    }
  }
  return Math.max(count, 0);
}

export function setRead(item, read) {
  if (item.read === read) return;
  item.savedRead ??= item.read;
  item.read = read;
  queue.set(item.id, item);
  epoch++;
  if (!timer) timer = setTimeout(flush, FLUSH_DELAY);
  changed();
}

export async function flush() {
  clearTimeout(timer);
  timer = null;
  if (sending.size) {         // one at a time, or an older change might win
    timer = setTimeout(flush, FLUSH_DELAY);
    return;
  }
  sending = queue;
  queue = new Map();
  const wanted = new Map([...sending.values()].map(item => [item, item.read]));
  let failed = false;
  let tree = null;
  for (const read of [true, false]) {
    const items = [...wanted.keys()].filter(i => wanted.get(i) === read && i.savedRead !== read);
    if (!items.length || failed) continue;
    try {
      tree = await post('mark', {ids: items.map(item => item.id), read}, true);
      items.forEach(item => { item.savedRead = read; });
    } catch (error) {
      notice(error.message, true);
      failed = true;
    }
  }
  if (failed) {
    queue = new Map([...sending, ...queue]);
    clearTimeout(timer);
    timer = setTimeout(flush, RETRY_DELAY);
  }
  sending = new Map();
  if (tree) setTree(tree); else changed();
}

/** Wait until everything is saved, e.g. before asking for unread items. */
export async function settle() {
  while (sending.size) await new Promise(resolve => setTimeout(resolve, 30));
  if (queue.size) await flush();
}

export async function poll() {
  const before = epoch;
  try {
    const tree = await get('tree', {}, true);
    if (epoch === before && !sending.size) setTree(tree);
  } catch { /* the next user action will report it */ }
}

addEventListener('pagehide', () => { if (queue.size) flush(); });
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { if (queue.size) flush(); } else poll();
});
setInterval(() => { if (!document.hidden) poll(); }, 30000);
