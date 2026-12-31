# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Read-only queries on Liferea's database.

Liferea keeps the database in WAL mode, so reading neither blocks it nor is
blocked by it. All changes go through `native.py`.
"""

import html
import re
import sqlite3
import threading
from urllib.parse import urljoin, urlsplit

SCHEMA_VERSION = "10"
SNIPPET_LENGTH = 200

_TAG = re.compile(r"</?[a-zA-Z][^<>]*>|<!--.*?-->", re.S)
_DROPPED = re.compile(r"<(script|style|title)\b.*?(</\1\s*>|\Z)", re.S | re.I)
_ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,30});")
_AUTHOR_LINK = re.compile(r"\s*\(<a [^>]*>[^<]*</a>\)")
_ENCLOSURE = re.compile(r"^enc:[01]?:([^:]*):(\d*):(.*)$", re.S)


def plain_text(markup):
    """Markup to one line of text. Tolerates stray "&" and "<" in plain text."""
    text = _TAG.sub(" ", _DROPPED.sub(" ", markup or ""))
    text = _ENTITY.sub(lambda m: html.unescape(m[0]), text)
    return " ".join(text.split())


def title_text(markup):
    text = _ENTITY.sub(lambda m: html.unescape(m[0]), _TAG.sub("", markup or ""))
    return " ".join(text.split())


def web_url(url, base=None):
    """An absolute http(s) URL, or None."""
    try:
        url = urljoin(base or "", (url or "").strip())
        return url if urlsplit(url).scheme in ("http", "https") else None
    except ValueError:
        return None


def _enclosure(value):
    match = _ENCLOSURE.match(value)
    mime, url = (match[1], match[3]) if match else ("", value)
    url = web_url(url)
    if not url or mime == "application/x-shockwave-flash":
        return None
    return {"url": url, "mime": mime}


def _marks(values):
    return ",".join("?" * len(values))


class Store:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10,
                                   check_same_thread=False)
        version = self._query("SELECT value FROM info WHERE name = 'schemaVersion'")
        if not version or str(version[0][0]) != SCHEMA_VERSION:
            self.close()
            raise RuntimeError(f"unknown Liferea database schema {version}")

    def close(self):
        with self._lock:
            self._db.close()

    def _query(self, sql, args=()):
        with self._lock:
            # Fetching everything ends the read transaction, which would
            # otherwise keep Liferea from checkpointing its log.
            return self._db.execute(sql, args).fetchall()

    def max_id(self):
        return self._query("SELECT max(item_id) FROM items")[0][0] or 0

    def _where(self, nodes, vfolder, starred, unread, search, max_id, before):
        # Comments are items too, but belong to no node of the feed list.
        where, args = ["i.comment = 0"], []
        if vfolder:
            where.append("i.item_id IN (SELECT item_id FROM search_folder_items WHERE node_id = ?)")
            args.append(vfolder)
        # A "+" keeps SQLite from using the index on node_id. With many feeds
        # that would be slower than reading the table in order.
        where.append(f"{'+' if len(nodes) > 30 else ''}i.node_id IN ({_marks(nodes)})")
        args += nodes
        if starred:
            where.append("i.marked = 1")
        if unread:
            where.append("i.read = 0")
        for word in search or ():
            pattern = "%" + re.sub(r"([\\%_])", r"\\\1", word) + "%"
            where.append("(i.title LIKE ? ESCAPE '\\' OR i.description LIKE ? ESCAPE '\\')")
            args += [pattern, pattern]
        if max_id is not None:
            where.append("i.item_id <= ?")
            args.append(max_id)
        if before is not None:
            where.append("i.date < ?")
            args.append(before)
        return where, args

    def stream(self, nodes, *, vfolder=None, starred=False, unread=False, search=None,
               max_id=None, oldest_first=False, after=None, limit=20):
        """Ids of one page of items, and the position to continue after."""
        where, args = self._where(nodes, vfolder, starred, unread, search, max_id, None)
        if after:
            where.append(f"(i.date, i.item_id) {'>' if oldest_first else '<'} (?, ?)")
            args += after
        order = "ASC" if oldest_first else "DESC"
        rows = self._query(
            f"SELECT i.item_id, i.date FROM items i WHERE {' AND '.join(where)} "
            f"ORDER BY i.date {order}, i.item_id {order} LIMIT ?", args + [limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        return [r[0] for r in rows], (rows[-1][1], rows[-1][0]) if more else None

    def unread_ids(self, nodes, *, vfolder=None, starred=False, search=None, max_id=None, before=None):
        where, args = self._where(nodes, vfolder, starred, True, search, max_id, before)
        return [r[0] for r in self._query(
            f"SELECT i.item_id FROM items i WHERE {' AND '.join(where)}", args)]

    def newest_unread(self, nodes, per_node=3):
        """{node id: [item ids]}, newest first."""
        found = {}
        for item_id, node in self._query("SELECT item_id, node_id FROM items "
                                         "WHERE comment = 0 AND read = 0 ORDER BY date DESC"):
            ids = found.setdefault(node, [])
            if len(ids) < per_node:
                ids.append(item_id)
        return {node: found[node] for node in nodes if node in found}

    def with_duplicates(self, item_ids):
        """`item_ids` plus the unread copies of those items in other feeds."""
        result = dict.fromkeys(item_ids)
        for chunk in _chunks(list(item_ids)):
            result.update(dict.fromkeys(r[0] for r in self._query(
                "SELECT d.item_id FROM items i JOIN items d ON d.source_id = i.source_id "
                f"WHERE i.item_id IN ({_marks(chunk)}) AND i.valid_guid = 1 "
                "AND d.read = 0 AND d.comment = 0", chunk)))
        return list(result)

    def items(self, item_ids, bases):
        """Item dicts for `item_ids`, in that order. `bases`: {node id: URL}"""
        rows, metadata = {}, {}
        for chunk in _chunks(item_ids):
            for row in self._query(
                    "SELECT item_id, node_id, title, read, marked, source, source_id, valid_guid, "
                    f"description, date FROM items WHERE item_id IN ({_marks(chunk)})", chunk):
                rows[row[0]] = row
            for item_id, key, value in self._query(
                    "SELECT item_id, key, value FROM metadata "
                    f"WHERE item_id IN ({_marks(chunk)}) ORDER BY item_id, nr", chunk):
                metadata.setdefault(item_id, {}).setdefault(key, []).append(value or "")
        return [_item(rows[i], metadata.get(i, {}), bases) for i in item_ids if i in rows]


def _item(row, metadata, bases):
    item_id, node, title, read, starred, source, source_id, valid_guid, description, date = row

    def first(*keys):
        return next((metadata[k][0] for k in keys if metadata.get(k)), "")

    content = first("richContent") or description or ""
    text = first("mediadescription")
    return {
        "id": item_id,
        "feed": node,
        "title": title_text(title),
        "link": web_url(source, bases.get(node)),
        "author": plain_text(_AUTHOR_LINK.sub("", first("author", "creator"))),
        "date": date or 0,
        "read": bool(read),
        "starred": bool(starred),
        # Untrusted. The browser sanitises it, see web/sanitize.js.
        "html": content,
        "text": "" if content else text,
        "snippet": plain_text((content or text)[:4000])[:SNIPPET_LENGTH],
        "thumb": web_url(first("mediathumbnail")),
        "media": [e for e in map(_enclosure, metadata.get("enclosure", ())) if e],
        # Items with the same key are copies of one another.
        "key": source_id if valid_guid and source_id else f"#{item_id}",
    }


def _chunks(values, size=500):
    for start in range(0, len(values), size):
        yield values[start:start + size]
