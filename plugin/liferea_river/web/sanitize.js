// SPDX-FileCopyrightText: 2026 Brett Viren
// SPDX-License-Identifier: AGPL-3.0-or-later

// Turns the untrusted HTML of a feed into safe DOM nodes.
//
// The markup is parsed into an inert document, and what is known to be
// harmless is rebuilt from that with createElement(). As the result is never
// written out and parsed again, markup that changes its meaning when parsed
// twice ("mutation XSS") gets nowhere.

const ALLOWED = new Set(`a abbr article aside audio b bdi bdo big blockquote br caption center cite
  code col colgroup dd del details dfn div dl dt em figcaption figure footer h1 h2 h3 h4 h5 h6
  header hr i img ins kbd li main mark ol p pre q rp rt ruby s samp section small source span
  strike strong sub summary sup table tbody td tfoot th thead time tr tt u ul var video wbr`
  .split(/\s+/));

// Dropped with their content. Any other unknown element leaves its content.
const DROPPED = new Set(`applet base button canvas dialog embed frame frameset head input link map
  meta object option select script style svg template textarea title`.split(/\s+/));

const ATTRIBUTES = {
  '*': ['title', 'dir', 'lang'],
  img: ['alt', 'width', 'height'],
  td: ['colspan', 'rowspan', 'align'],
  th: ['colspan', 'rowspan', 'align'],
  ol: ['start', 'reversed', 'type'],
  li: ['value'],
  source: ['type'],
  time: ['datetime'],
  video: ['width', 'height'],
};

const VOID = /^(area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)$/i;

export function safeUrl(value, base, protocols = ['http:', 'https:']) {
  if (!value) return null;
  try {
    const url = new URL(value.trim(), base ?? undefined);
    return protocols.includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

const imageUrl = (value, base) =>
  /^\s*data:image\//i.test(value ?? '') ? value.trim() : safeUrl(value, base);

/** The embeddable player of a YouTube or Vimeo address, or null. */
export function videoPlayer(address) {
  const url = safeUrl(address, 'https://example.invalid/');
  if (!url) return null;
  const {hostname, pathname, searchParams} = new URL(url);
  const host = hostname.replace(/^(www|m)\./, '');
  let id = null;
  if (host === 'youtu.be') id = pathname.slice(1);
  else if (host === 'youtube.com' || host === 'youtube-nocookie.com') {
    id = pathname === '/watch' ? searchParams.get('v')
      : pathname.match(/^\/(?:embed|shorts|v|live)\/([^/]+)/)?.[1];
  } else if (host === 'vimeo.com' || host === 'player.vimeo.com') {
    const number = pathname.match(/^\/(?:video\/)?(\d+)/)?.[1];
    return number ? `https://player.vimeo.com/video/${number}` : null;
  }
  return /^[\w-]{11}$/.test(id ?? '') ? `https://www.youtube-nocookie.com/embed/${id}` : null;
}

export function videoFrame(player, autoplay = false) {
  const frame = document.createElement('iframe');
  frame.className = 'player';
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-popups allow-presentation');
  frame.allow = 'autoplay; encrypted-media; fullscreen; picture-in-picture';
  frame.allowFullscreen = true;
  frame.loading = 'lazy';
  // YouTube plays nothing for pages that withhold their origin.
  frame.referrerPolicy = 'strict-origin-when-cross-origin';
  frame.src = player + (autoplay ? '?autoplay=1' : '');
  return frame;
}

function rebuild(node, base) {
  const tag = node.localName;
  if (tag === 'iframe') {
    const player = videoPlayer(node.getAttribute('src'));
    if (player) return videoFrame(player);
    const url = safeUrl(node.getAttribute('src'), base);
    if (!url) return null;
    const link = document.createElement('a');
    setLink(link, url);
    link.textContent = `[Embedded content from ${new URL(url).hostname}]`;
    return link;
  }
  const el = document.createElement(tag);
  for (const name of [...ATTRIBUTES['*'], ...(ATTRIBUTES[tag] ?? [])]) {
    if (node.hasAttribute(name)) el.setAttribute(name, node.getAttribute(name));
  }
  if (tag === 'a') {
    const url = safeUrl(node.getAttribute('href'), base, ['http:', 'https:', 'mailto:']);
    if (url) setLink(el, url);
  } else if (tag === 'img') {
    // Images some sites only load from a script have the address elsewhere.
    const lazy = node.getAttribute('data-src') ?? node.getAttribute('data-lazy-src');
    const src = imageUrl(lazy, base) ?? imageUrl(node.getAttribute('src'), base);
    const tracker = node.getAttribute('width') === '1' || node.getAttribute('height') === '1';
    if (!src || tracker) return null;
    el.loading = 'lazy';
    el.src = src;
  } else if (tag === 'audio' || tag === 'video') {
    el.controls = true;
    el.preload = 'none';
    const src = safeUrl(node.getAttribute('src'), base);
    const poster = imageUrl(node.getAttribute('poster'), base);
    if (src) el.src = src;
    if (poster && tag === 'video') el.poster = poster;
  } else if (tag === 'source') {
    const src = safeUrl(node.getAttribute('src'), base);
    if (!src) return null;
    el.src = src;
  }
  return el;
}

export function setLink(link, url) {
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
}

function copy(from, to, base) {
  for (const node of from.childNodes) {
    if (node.nodeType === Node.TEXT_NODE) {
      to.append(node.data);
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      const tag = node.localName;
      if (DROPPED.has(tag)) continue;
      if (tag === 'source' && !/^(audio|video)$/.test(from.localName)) continue;
      if (!ALLOWED.has(tag) && tag !== 'iframe') {
        copy(node, to, base);
        continue;
      }
      const el = rebuild(node, base);
      if (!el) continue;
      to.append(el);
      if (tag !== 'iframe') copy(node, el, base);
    }
  }
}

/** @param html  untrusted markup  @param base  resolves relative addresses */
export function sanitize(html, base) {
  // Liferea stores XHTML, in which "<p/>" is an empty paragraph. To an HTML
  // parser it is an opening tag.
  const markup = html.replace(/<([a-zA-Z][\w:-]*)((?:\s[^<>]*["'\s])?)\/>/g,
    (all, tag, attributes) => VOID.test(tag) ? all : `<${tag}${attributes}></${tag}>`)
    // These are dropped below in any case, but the browser would log a
    // violation of our Content-Security-Policy for each as it parses them.
    .replace(/<[a-zA-Z][^>]*>/g, tag => tag.replace(/(\s)style(\s*=)/gi, '$1data-style$2'));
  const result = document.createDocumentFragment();
  copy(new DOMParser().parseFromString(markup, 'text/html').body, result, base);
  return result;
}

/** Plain text with its web addresses made into links. */
export function linkify(text) {
  const result = document.createDocumentFragment();
  let end = 0;
  for (const match of text.matchAll(/https?:\/\/[^\s<>"]*[^\s<>".,;:!?)\]]/g)) {
    result.append(text.slice(end, match.index));
    const url = safeUrl(match[0]);
    if (url) {
      const link = document.createElement('a');
      setLink(link, url);
      link.textContent = match[0];
      result.append(link);
    } else {
      result.append(match[0]);
    }
    end = match.index + match[0].length;
  }
  result.append(text.slice(end));
  return result;
}
