// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// Start-up, navigation, the toolbar and the keyboard.

import {$, attempt, countText, get, h, notice, post, shortDate} from './util.js';
import {loadState, onChange, poll, setPref, setPrefEntry, setTree, settle, state, unread} from './state.js';
import {cursorNode, cursorStream, initSidebar, isFolder, moveCursor, setSelected, streamOf,
        toggleFolder} from './sidebar.js';
import * as river from './stream.js';
import * as dialogs from './dialogs.js';

const DAY = 86400;
let route = {name: 'home'};

// Navigation. Addresses are #home, #all, #starred, #node/<id> and
// #search/<stream name>/<words>, the last two parts being URI encoded.

function parseRoute() {
  const [name, ...rest] = location.hash.slice(1).split('/');
  if (name === 'search' && rest.length === 2) {
    return {name: decodeURIComponent(rest[0]), query: decodeURIComponent(rest[1])};
  }
  if (name === 'node' && rest[0]) return {name: `node/${decodeURIComponent(rest[0])}`};
  return {name: ['home', 'all', 'starred'].includes(name) ? name : state.prefs.startPage};
}

const routeNode = () => route.name.startsWith('node/') ? state.nodes.get(route.name.slice(5)) : null;

function streamTitle(name) {
  if (name === 'all') return 'All items';
  if (name === 'starred') return 'Starred items';
  return state.nodes.get(name.slice(5))?.title ?? 'Unknown subscription';
}

/** What applies to this stream, else the default. */
function option(name) {
  if (name === 'show' && (route.query || route.name === 'starred')) return state.prefs.streams[streamKey()]?.show ?? 'all';
  return state.prefs.streams[streamKey()]?.[name] ?? state.prefs[name];
}
const streamKey = () => route.query ? 'search' : route.name;

function setOption(name, value) {
  setPrefEntry('streams', streamKey(), {...state.prefs.streams[streamKey()], [name]: value});
  render();
}

export function navigate(name, query) {
  const hash = query ? `#search/${encodeURIComponent(name)}/${encodeURIComponent(query)}` : `#${name}`;
  if (location.hash === hash) render(); else location.hash = hash;
}

function render() {
  route = parseRoute();
  document.body.classList.remove('nav-open');
  dialogs.closeMenu();
  setSelected(route.query ? null : route.name);
  const home = route.name === 'home' && !route.query;
  document.body.classList.toggle('home', home);
  $('search-text').value = route.query ?? '';
  const scopes = [['all', 'All items'], ['starred', 'Starred items']];
  if (routeNode()) scopes.push([route.name, routeNode().title]);
  $('search-scope').replaceChildren(...scopes.map(([value, title]) => h('option', {value}, title)));
  $('search-scope').value = home ? 'all' : route.name;
  if (home) {
    showHome();
  } else {
    river.open({
      name: route.name,
      title: route.query ? `Search results for “${route.query}” in ${streamTitle(route.name)}` : streamTitle(route.name),
      link: route.query ? null : routeNode()?.url,
      view: option('view'), show: option('show'), order: option('order'), query: route.query,
      onShowAll: () => setOption('show', 'all'),
    });
  }
  updateBar();
  $('scroll').focus({preventScroll: true});
}

function updateBar() {
  const total = unread();
  document.title = `Liferea River${total ? ` (${countText(total)})` : ''}`;
  const node = routeNode();
  const n = route.query || route.name === 'starred' ? null : unread(node ?? undefined);
  $('show-new').textContent = n === null ? 'New items' : `${countText(n)} new item${n === 1 ? '' : 's'}`;
  for (const [name, values] of [['show', ['new', 'all']], ['view', ['expanded', 'list']]]) {
    for (const value of values) $(`${name}-${value}`).setAttribute('aria-pressed', option(name) === value);
  }
  $('node-menu').textContent = !node ? 'View settings… ▾' : isFolder(node) ? 'Folder settings… ▾'
    : node.type === 'feed' ? 'Feed settings… ▾' : 'View settings… ▾';
}

// Home: a look at what is new

async function showHome() {
  river.close();
  $('heading').replaceChildren('Home');
  await settle();
  const data = await attempt(() => get('home'));
  if (!data || route.name !== 'home') return;
  const isIn = (item, node) => {
    for (let n = state.nodes.get(item.feed); n; n = n.parent) if (n === node) return true;
    return false;
  };
  const boxes = state.tree.children.filter(node => node.type !== 'vfolder' && unread(node)).map(node => {
    const items = data.items.filter(item => isIn(item, node)).sort((a, b) => b.date - a.date).slice(0, 4);
    return h('section', {class: 'box'},
      h('h2', {}, h('a', {href: `#${streamOf(node)}`}, node.title), h('span', {class: 'count'}, ` (${countText(unread(node))})`)),
      h('ul', {}, items.map(item => h('li', {},
        h('div', {class: 'clamp'}, h('a', {href: `#node/${item.feed}`}, item.title || '(title unknown)'),
          h('span', {class: 'snippet'}, ` – ${item.snippet}`)),
        h('small', {}, `${state.nodes.get(item.feed)?.title ?? ''}, ${shortDate(item.date)}`)))));
  });
  $('entries').replaceChildren(h('div', {class: 'boxes'},
    boxes.length ? boxes : h('p', {}, 'You have read everything. ', h('a', {href: '#all'}, 'Show all items'))));
}

// Actions

function markAll(days) {
  const {name, query} = route;
  const {maxId, options} = river.river;
  if (!options || !maxId) return;
  const run = async () => {
    await settle();
    const body = {stream: name, q: query, max_id: maxId};
    if (days) body.before = Math.floor(Date.now() / 1000) - days * DAY;
    const tree = await attempt(() => post('mark-all', body));
    if (!tree) return;
    setTree(tree);
    render();
  };
  if (state.prefs.confirmMarkAll) {
    const which = days ? `all items older than ${days === 1 ? 'a day' : `${days} days`}` : 'all items';
    dialogs.confirmation('Mark all as read', `Mark ${which} in “${options.title}” as read?`, 'Mark as read', run);
  } else {
    run();
  }
}

function folders(except) {
  const found = [['', '(none)']];
  const visit = (node, path) => {
    for (const child of node.children) {
      if (!isFolder(child) || !child.local || child === except) continue;
      found.push([child.id, path + child.title]);
      visit(child, `${path}${child.title} / `);
    }
  };
  visit(state.tree, '');
  return found;
}

function subscribe() {
  dialogs.subscribeDialog(folders(), async (url, folder) => {
    const added = await attempt(() => post('subscribe', {url, folder: folder || null}));
    if (!added) return;
    setTree(added.tree);
    navigate(`node/${added.id}`);
    notice('Subscribed. Liferea is fetching the items…');
    // The items arrive once Liferea has fetched the feed.
    for (let tries = 0; tries < 20; tries++) {
      await new Promise(resolve => setTimeout(resolve, 1500));
      await poll();
      const node = state.nodes.get(added.id);
      if (route.name !== `node/${added.id}` || river.river.entries.length) return;
      if (node && unread(node)) {
        render();
        return;
      }
    }
  });
}

const change = async (call, body) => {
  const tree = await attempt(() => post(call, body));
  if (tree) {
    setTree(tree);
    updateBar();
  }
  return tree;
};

function nodeActions(node) {
  const items = [{
    label: isFolder(node) ? 'Update all feeds in this folder' : 'Update this feed now',
    action: async () => {
      if (await attempt(() => post('update', {id: node.id}))) notice('Liferea is updating…');
    },
  }];
  if (!node.local) return items;
  items.push({
    label: 'Rename…',
    action: () => dialogs.prompt('Rename', 'New name', node.title, 'Rename', async title => {
      if (await change('rename', {id: node.id, title}) && route.name === streamOf(node)) render();
    }),
  }, {
    label: 'Move to folder…',
    action: () => dialogs.chooseFolder(`Move “${node.title}”`, folders(node), node.parent?.parent ? node.parent.id : '',
                                       folder => change('move', {id: node.id, folder: folder || null})),
  });
  if (node.type === 'feed') {
    items.push(null, {
      label: 'Unsubscribe…',
      danger: true,
      action: () => dialogs.confirmation('Unsubscribe', `Remove “${node.title}” and all of its items from Liferea?`,
        'Unsubscribe', async () => {
          if (await change('unsubscribe', {id: node.id}) && route.name === streamOf(node)) navigate('home');
        }),
    });
  }
  return items;
}

function openNodeMenu(anchor, node) {
  if (node.type === 'vfolder') {
    dialogs.openMenu(anchor, [{label: 'Open', action: () => navigate(streamOf(node))}]);
  } else {
    dialogs.openMenu(anchor, nodeActions(node));
  }
}

function streamMenu(anchor) {
  const node = routeNode();
  dialogs.openMenu(anchor, [
    {label: 'Sort by newest', checked: option('order') === 'newest', action: () => setOption('order', 'newest')},
    {label: 'Sort by oldest', checked: option('order') === 'oldest', action: () => setOption('order', 'oldest')},
    ...(node && node.type !== 'vfolder' && !route.query ? [null, ...nodeActions(node)] : []),
  ]);
}

function treeMenu(anchor) {
  const only = state.prefs.updatedOnly;
  const choose = value => { setPref('updatedOnly', value); setSelected(route.query ? null : route.name); };
  dialogs.openMenu(anchor, [
    {label: 'Show all', checked: !only, action: () => choose(false)},
    {label: 'Show updated', checked: only, action: () => choose(true)},
    null,
    {label: 'Update all feeds now', action: async () => {
      if (await attempt(() => post('update', {}))) notice('Liferea is updating all feeds…');
    }},
  ]);
}

function settings() {
  dialogs.settingsDialog(state.prefs, async values => {
    await attempt(() => post('prefs', values));
    Object.assign(state.prefs, values);
    render();
  });
}

function toggleNav() {
  if (matchMedia('(max-width: 760px)').matches) {
    document.body.classList.toggle('nav-open');
  } else {
    setPref('navHidden', !state.prefs.navHidden);
    document.body.classList.toggle('nav-hidden', state.prefs.navHidden);
  }
}

function zoom(by) {
  setPref('zoom', by ? Math.min(Math.max(state.prefs.zoom + by, 60), 200) : 100);
  applyZoom();
}
const applyZoom = () => { $('entries').style.fontSize = `${state.prefs.zoom}%`; };

function openFinder(foldersOnly) {
  const targets = foldersOnly ? [] : [['all', 'All items'], ['starred', 'Starred items']];
  for (const node of state.nodes.values()) {
    if (node.parent && (!foldersOnly || isFolder(node))) targets.push([streamOf(node), node.title]);
  }
  dialogs.finder(foldersOnly ? 'Go to folder' : 'Go to subscription', targets, stream => navigate(stream));
}

// Keyboard

const KEYS = {
  j: () => river.step(1),
  k: () => river.step(-1),
  n: () => river.step(1, false),
  p: () => river.step(-1, false),
  ' ': event => river.page(event.shiftKey ? -1 : 1),
  o: () => river.toggleOpen(),
  Enter: () => river.toggleOpen(),
  s: () => river.toggleStar(),
  m: () => river.toggleRead(),
  v: () => river.openOriginal(),
  e: () => river.email(),
  A: () => markAll(),
  N: () => moveCursor(1),
  P: () => moveCursor(-1),
  X: () => { const node = cursorNode(); if (node && isFolder(node)) toggleFolder(node); },
  O: () => navigate(cursorStream() ?? 'home'),
  1: () => route.name !== 'home' && setOption('view', 'expanded'),
  2: () => route.name !== 'home' && setOption('view', 'list'),
  r: () => render(),
  u: toggleNav,
  a: subscribe,
  '/': () => { $('search-text').focus(); $('search-text').select(); },
  '=': () => zoom(10),
  '+': () => zoom(10),
  '-': () => zoom(-10),
  0: () => zoom(0),
  '?': () => help(),
};
const GO_KEYS = {
  h: () => navigate('home'),
  a: () => navigate('all'),
  s: () => navigate('starred'),
  u: () => openFinder(false),
  t: () => openFinder(true),
};

const help = () => dialogs.helpDialog([
  ['Navigation', [
    ['j / k', 'next / previous item'], ['n / p', 'item scan down / up (list view only)'],
    ['Space / Shift+Space', 'page down / up, then next / previous item'],
    ['o or Enter', 'expand or collapse item (list view only)'],
    ['Shift+N / Shift+P', 'next / previous subscription'],
    ['Shift+O', 'open subscription or folder'], ['Shift+X', 'expand or collapse folder']]],
  ['Acting on items', [
    ['s', 'star item'], ['m', 'mark item as read / unread'], ['v', 'view original'], ['e', 'email item'],
    ['Shift+A', 'mark all as read']]],
  ['Jumping', [
    ['g then h', 'go home'], ['g then a', 'go to all items'], ['g then s', 'go to starred items'],
    ['g then u', 'go to subscription…'], ['g then t', 'go to folder…']]],
  ['Application', [
    ['r', 'refresh'], ['u', 'full screen: hide the subscription list'], ['1 / 2', 'expanded / list view'],
    ['/', 'search'], ['a', 'add a subscription'], ['= / - / 0', 'larger / smaller / normal text'],
    ['?', 'this help']]],
]);

let prefix = 0;               // when "g" was pressed

document.addEventListener('keydown', event => {
  if (dialogs.menuKey(event) || dialogs.dialogOpen()) return;
  if (event.ctrlKey || event.altKey || event.metaKey) return;
  const {target} = event;
  if (target.closest('input:not([type=checkbox]), textarea, select')) {
    if (event.key === 'Escape') $('scroll').focus({preventScroll: true});
    return;
  }
  // Leave these to a control reached with the Tab key.
  if ((event.key === 'Enter' || event.key === ' ') && target.closest('a, button, input, audio, video')) return;
  const isGo = Date.now() - prefix < 1500;
  prefix = event.key === 'g' && !isGo ? Date.now() : 0;
  if (prefix) return;
  const action = (isGo ? GO_KEYS : KEYS)[event.key];
  if (!action) return;
  event.preventDefault();
  action(event);
});

// A button that was clicked would otherwise take the space bar.
document.addEventListener('click', event => {
  if (event.detail && event.target.closest('button, a, input[type=checkbox]')
      && !event.target.closest('dialog, .menu') && !dialogs.dialogOpen()
      && !document.activeElement.closest('.menu')) {
    $('scroll').focus({preventScroll: true});
  }
  // Following a link to where we are already means refresh.
  const link = event.target.closest('a[href^="#"]');
  if (link && link.hash === location.hash && !event.ctrlKey && !event.metaKey) render();
});

const ON_CLICK = {
  'nav-toggle': toggleNav,
  help,
  settings,
  subscribe,
  refresh: render,
  prev: () => river.step(-1),
  next: () => river.step(1),
  'mark-all': () => markAll(),
  'show-new': () => setOption('show', 'new'),
  'show-all': () => setOption('show', 'all'),
  'view-expanded': () => setOption('view', 'expanded'),
  'view-list': () => setOption('view', 'list'),
  'tree-menu': event => treeMenu(event.currentTarget),
  'node-menu': event => streamMenu(event.currentTarget),
  'mark-menu': event => dialogs.openMenu(event.currentTarget, [
    {label: 'Items older than a day', action: () => markAll(1)},
    {label: 'Items older than a week', action: () => markAll(7)},
    {label: 'Items older than two weeks', action: () => markAll(14)},
  ]),
};

async function start() {
  if (!await attempt(async () => { await loadState(); return true; })) {
    setTimeout(start, 5000);
    return;
  }
  document.body.classList.toggle('nav-hidden', state.prefs.navHidden);
  applyZoom();
  for (const [id, action] of Object.entries(ON_CLICK)) $(id).addEventListener('click', action);
  $('search').addEventListener('submit', event => {
    event.preventDefault();
    const query = $('search-text').value.trim();
    if (query) navigate($('search-scope').value, query);
  });
  initSidebar(openNodeMenu);
  onChange(updateBar);
  addEventListener('hashchange', render);
  render();
}

start();
