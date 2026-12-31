// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pop-up menus and dialogs.

import {$, h} from './util.js';

let menu = null;

export function closeMenu() {
  menu?.remove();
  menu = null;
}

/** @param items  [{label, action, checked, danger}], null for a separator */
export function openMenu(anchor, items) {
  const again = menu?.anchor === anchor;
  closeMenu();
  if (again) return;
  menu = h('div', {class: 'menu', role: 'menu'}, items.map(item => item === null ? h('hr')
    : h('button', {
      role: item.checked === undefined ? 'menuitem' : 'menuitemcheckbox',
      'aria-checked': item.checked === undefined ? null : String(item.checked),
      class: item.danger ? 'danger' : null,
      onclick: () => { closeMenu(); item.action(); },
    }, item.label)));
  menu.anchor = anchor;
  document.body.append(menu);
  const at = anchor.getBoundingClientRect();
  menu.style.left = `${Math.max(4, Math.min(at.left, innerWidth - menu.offsetWidth - 8))}px`;
  menu.style.top = `${Math.max(4, Math.min(at.bottom + 2, innerHeight - menu.offsetHeight - 8))}px`;
  menu.querySelector('button')?.focus();
}

document.addEventListener('pointerdown', event => {
  if (menu && !menu.contains(event.target) && !menu.anchor.contains(event.target)) closeMenu();
});

/** Keys while a menu is open. Returns whether the event was used. */
export function menuKey(event) {
  if (!menu) return false;
  const buttons = [...menu.querySelectorAll('button')];
  const step = {ArrowDown: 1, j: 1, ArrowUp: -1, k: -1}[event.key];
  if (event.key === 'Escape' || event.key === 'Tab') {
    const {anchor} = menu;
    closeMenu();
    anchor.focus();
  } else if (step) {
    const index = buttons.indexOf(document.activeElement) + step;
    buttons[(index + buttons.length) % buttons.length].focus();
  } else {
    return event.key !== 'Enter' && event.key !== ' ';
  }
  event.preventDefault();
  return true;
}

export const dialogOpen = () => Boolean(document.querySelector('dialog[open]'));

function dialog(title, content, buttons, onOk) {
  const el = h('dialog', {},
    h('form', {method: 'dialog', onsubmit: event => {
      event.preventDefault();
      el.close();
      onOk?.();
    }}, h('h2', {}, title), content,
    h('div', {class: 'buttons'},
      h('button', {class: 'primary'}, buttons[0]),
      buttons[1] && h('button', {type: 'button', onclick: () => el.close()}, buttons[1]))));
  el.addEventListener('close', () => { el.remove(); $('scroll').focus({preventScroll: true}); });
  document.body.append(el);
  el.showModal();
  return el;
}

export const confirmation = (title, text, ok, onOk) =>
  dialog(title, h('p', {}, text), [ok, 'Cancel'], onOk);

export function prompt(title, label, value, ok, onOk) {
  const input = h('input', {type: 'text', value, required: true, autocomplete: 'off'});
  dialog(title, h('label', {class: 'field'}, label, input), [ok, 'Cancel'], () => onOk(input.value));
  input.select();
}

/** @param choices  [[value, label], ...] */
export const choice = (label, choices, value) => {
  const select = h('select', {}, choices.map(([v, text]) => h('option', {value: v}, text)));
  select.value = value;
  return {el: h('label', {class: 'field'}, label, select), get value() { return select.value; }};
};

const checkbox = (label, checked) => {
  const input = h('input', {type: 'checkbox', checked});
  return {el: h('label', {class: 'check'}, input, ` ${label}`), get value() { return input.checked; }};
};

export function subscribeDialog(folders, onOk) {
  const url = h('input', {type: 'text', inputmode: 'url', required: true, autocomplete: 'off',
                          placeholder: 'example.com or the address of a feed'});
  const folder = choice('Folder', folders, '');
  dialog('Add a subscription', [h('label', {class: 'field'}, 'Address', url), folder.el],
         ['Add', 'Cancel'], () => onOk(url.value, folder.value));
}

export function chooseFolder(title, folders, value, onOk) {
  const folder = choice('Folder', folders, value);
  dialog(title, folder.el, ['Move', 'Cancel'], () => onOk(folder.value));
}

export function settingsDialog(prefs, onOk) {
  const fields = {
    startPage: choice('Start page', [['home', 'Home'], ['all', 'All items']], prefs.startPage),
    view: choice('Default view', [['expanded', 'Expanded'], ['list', 'List']], prefs.view),
    show: choice('Show by default', [['new', 'New items'], ['all', 'All items']], prefs.show),
    order: choice('Default order', [['newest', 'Newest first'], ['oldest', 'Oldest first']], prefs.order),
    scrollTracking: checkbox('In expanded view, mark items as read when you scroll past them', prefs.scrollTracking),
    confirmMarkAll: checkbox('Confirm when marking all as read', prefs.confirmMarkAll),
  };
  dialog('Settings', Object.values(fields).map(field => field.el), ['Save', 'Cancel'],
         () => onOk(Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, field.value]))));
}

/** Type part of a name to go there. @param targets [[stream, title], ...] */
export function finder(title, targets, onOk) {
  const input = h('input', {type: 'text', autocomplete: 'off', 'aria-label': title});
  const list = h('ul', {class: 'finder'});
  let found = [];
  let index = 0;
  const update = () => {
    const words = input.value.toLowerCase().split(/\s+/);
    found = targets.filter(([, name]) => words.every(word => name.toLowerCase().includes(word))).slice(0, 12);
    index = Math.min(index, Math.max(found.length - 1, 0));
    list.replaceChildren(...found.map(([stream, name], i) =>
      h('li', {class: i === index ? 'chosen' : null, onclick: () => { el.close(); onOk(stream); }}, name)));
  };
  input.addEventListener('input', () => { index = 0; update(); });
  input.addEventListener('keydown', event => {
    const step = {ArrowDown: 1, ArrowUp: -1}[event.key];
    if (!step || !found.length) return;
    event.preventDefault();
    index = (index + step + found.length) % found.length;
    update();
  });
  const el = dialog(title, [input, list], ['Go', 'Cancel'], () => found[index] && onOk(found[index][0]));
  input.focus();
  update();
}

export function helpDialog(shortcuts) {
  dialog('Keyboard shortcuts', h('div', {class: 'shortcuts'}, shortcuts.map(([title, keys]) =>
    h('table', {}, h('caption', {}, title), h('tbody', {}, keys.map(([key, text]) =>
      h('tr', {}, h('th', {}, key), h('td', {}, text))))))), ['Close']);
}
