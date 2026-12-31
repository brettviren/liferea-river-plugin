// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// DOM, HTTP and date helpers.

export const $ = id => document.getElementById(id);

/** Create an element. Strings become text nodes, never markup. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith('on')) el.addEventListener(name.slice(2), value);
    else if (name === 'data') Object.assign(el.dataset, value);
    else if (name === 'value' || name === 'checked') el[name] = value;
    else el.setAttribute(name, value === true ? '' : value);
  }
  el.append(...children.flat().filter(c => c !== null && c !== undefined && c !== false));
  return el;
}

let busy = 0;
let noticeTimer;

function showStatus(text, isError) {
  $('status').textContent = text;
  $('status').classList.toggle('error', Boolean(isError));
  $('status').hidden = !text;
}

export function notice(text, isError = false) {
  showStatus(text, isError);
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { noticeTimer = null; showStatus(busy ? 'Loading…' : ''); },
                           isError ? 8000 : 4000);
}

async function request(path, options, quiet) {
  if (!quiet && ++busy && !noticeTimer) showStatus('Loading…');
  try {
    let response;
    try {
      response = await fetch(`api/${path}`, options);
    } catch {
      throw new Error('Cannot reach Liferea. Is it running?');
    }
    const data = await response.json().catch(() => null);
    if (!response.ok || data === null) {
      throw new Error(data?.error ?? `Liferea answered with error ${response.status}`);
    }
    return data;
  } finally {
    if (!quiet && --busy === 0 && !noticeTimer) showStatus('');
  }
}

export const get = (path, query = {}, quiet = false) =>
  request(`${path}?${new URLSearchParams(query)}`, {}, quiet);

export const post = (path, body, quiet = false) =>
  request(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-River': '1'},
    body: JSON.stringify(body),
    keepalive: true,      // lets the last items read be saved as the page closes
  }, quiet);

/** Run an async action, and tell the user if it fails. */
export async function attempt(action) {
  try {
    return await action();
  } catch (error) {
    notice(error.message, true);
    return undefined;
  }
}

const TIME = new Intl.DateTimeFormat(undefined, {timeStyle: 'short'});
const DAY = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium'});
const FULL = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});
const AGO = new Intl.RelativeTimeFormat(undefined, {numeric: 'auto'});

/** The time for today's items, the date for older ones. */
export function shortDate(seconds) {
  if (!seconds) return '';
  const date = new Date(seconds * 1000);
  return (date.toDateString() === new Date().toDateString() ? TIME : DAY).format(date);
}

export function longDate(seconds) {
  if (!seconds) return '';
  const age = seconds - Date.now() / 1000;
  const [unit, size] = [['day', 86400], ['hour', 3600], ['minute', 60]]
    .find(([, s]) => Math.abs(age) >= s) ?? ['minute', 60];
  const full = FULL.format(new Date(seconds * 1000));
  return Math.abs(age) < 30 * 86400 ? `${full} (${AGO.format(Math.round(age / size), unit)})` : full;
}

export const countText = n => n > 1000 ? '1000+' : String(n);
