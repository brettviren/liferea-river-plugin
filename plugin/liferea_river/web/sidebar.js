// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// The subscription list on the left.

import {$, countText, h} from './util.js';
import {onChange, setPrefEntry, state, unread} from './state.js';

const PLACES = [['home', 'Home'], ['all', 'All items'], ['starred', 'Starred items']];

let rows = new Map();         // stream name -> {row, count, id}
let shape = null;             // what the list was last built from
let selected = 'home';
let cursor = null;            // stream name picked with Shift+N / Shift+P
let nodeMenu = () => {};

export const streamOf = node => `node/${node.id}`;
export const isFolder = node => node.type === 'folder';

// Rows outlive the tree they were built from: it is replaced on every update.
const latest = id => state.nodes.get(id);

const isCollapsed = node => state.prefs.collapsed[node.id] ?? false;

export function toggleFolder(node) {
  setPrefEntry('collapsed', node.id, !isCollapsed(node));
  refresh();
}

export function initSidebar(openNodeMenu) {
  nodeMenu = openNodeMenu;
  onChange(refresh);
  refresh();
}

export function setSelected(stream) {
  selected = stream;
  cursor = null;
  refresh();
  rows.get(stream)?.row.scrollIntoView({block: 'nearest'});
}

function buildRow(stream, title, node) {
  const count = h('span', {class: 'count'});
  const row = h('div', {class: 'row'},
    node && isFolder(node) && h('button', {
      class: 'twisty', tabindex: -1, 'aria-label': `Expand or collapse ${title}`,
      onclick: () => toggleFolder(latest(node.id)),
    }),
    h('a', {href: `#${stream}`, title},
      node && (node.type === 'feed'
        ? h('img', {src: `favicon/${encodeURIComponent(node.id)}`, alt: '', width: 16, height: 16, loading: 'lazy'})
        : h('span', {class: `icon ${node.type}`})),
      h('span', {class: 'name'}, title), count),
    node && h('button', {
      class: 'more', tabindex: -1, 'aria-label': `Settings of ${title}`,
      onclick: event => nodeMenu(event.currentTarget, latest(node.id)),
    }, '▾'));
  rows.set(stream, {row, count, id: node?.id});
  return row;
}

function buildNodes(nodes) {
  return nodes.map(node => {
    const row = buildRow(streamOf(node), node.title, node);
    return h('li', {}, row, isFolder(node) && h('ul', {}, buildNodes(node.children)));
  });
}

function refresh() {
  const describe = node => [node.id, node.title, node.type, node.children.map(describe)];
  const now = JSON.stringify(describe(state.tree));
  if (now !== shape) {
    shape = now;
    rows = new Map();
    $('places').replaceChildren(...PLACES.map(([stream, title]) => h('li', {}, buildRow(stream, title, null))));
    $('tree').replaceChildren(...buildNodes(state.tree.children));
  }
  for (const [stream, {row, count, id}] of rows) {
    const node = id && latest(id);
    const n = node ? unread(node) : stream === 'all' ? unread() : 0;
    const text = n ? `(${countText(n)})` : '';
    if (count.textContent !== text) count.textContent = text;
    count.title = n > 1000 ? `${n} new items` : '';
    row.classList.toggle('unread', n > 0);
    row.classList.toggle('selected', stream === selected);
    row.classList.toggle('cursor', stream === cursor);
    if (node) {
      row.classList.toggle('broken', !node.ok);
      const li = row.parentElement;
      if (isFolder(node)) li.classList.toggle('collapsed', isCollapsed(node));
      li.hidden = state.prefs.updatedOnly && !n && !li.querySelector('.selected') && stream !== selected;
    }
  }
}

/** Move the cursor to the next (1) or previous (-1) visible subscription. */
export function moveCursor(step) {
  const visible = [...rows.keys()].filter(stream => rows.get(stream).row.offsetParent);
  const index = visible.indexOf(cursor ?? selected);
  cursor = visible[Math.min(Math.max(index + step, 0), visible.length - 1)];
  refresh();
  rows.get(cursor)?.row.scrollIntoView({block: 'nearest'});
}

export const cursorStream = () => cursor ?? selected;
export const cursorNode = () => latest(rows.get(cursorStream())?.id);
