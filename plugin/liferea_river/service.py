# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the web UI can ask for, independent of HTTP."""

import re
from urllib.parse import urlsplit

from .native import NativeError

PAGE = 20
MAX_PAGE = 100


class BadRequest(Exception):
    """The message is shown to the user."""


def _walk(node):
    for child in node["children"]:
        yield child
        yield from _walk(child)


def _int(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise BadRequest(f"{name} must be a number")
    try:
        return int(value)
    except ValueError:
        raise BadRequest(f"{name} must be a number") from None


def _string(value, name, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise BadRequest(f"{name} is missing or not valid")
    return value.strip()


class Service:
    """`native` is only touched through `main`, i.e. on the GTK main thread."""

    def __init__(self, native, main, store, prefs):
        self._native = native
        self._main = main
        self._store = store
        self._prefs = prefs

    def _tree(self):
        return self._main.call(self._native.tree)

    # Reading

    def tree(self, _query=None):
        return self._tree()

    def prefs(self, _query=None):
        return self._prefs.get()

    def _scope(self, stream, tree):
        """Store arguments for a stream name, e.g. "all" or "node/abcdefg"."""
        nodes = {node["id"]: node for node in _walk(tree)}
        feeds = [n["id"] for n in nodes.values() if n["type"] in ("feed", "newsbin")]
        if stream == "all":
            return {"nodes": feeds}
        if stream == "starred":
            return {"nodes": feeds, "starred": True}
        kind, _, node_id = (stream or "").partition("/")
        if kind != "node" or node_id not in nodes:
            raise BadRequest("that subscription does not exist any more")
        node = nodes[node_id]
        if node["type"] == "vfolder":
            return {"nodes": feeds, "vfolder": node_id}
        return {"nodes": [n["id"] for n in [node, *_walk(node)] if n["type"] in ("feed", "newsbin")]}

    @staticmethod
    def _bases(tree):
        return {node["id"]: node["url"] for node in _walk(tree)}

    def stream(self, query):
        """One page of items.

        `stream`: "all", "starred" or "node/<id>"; `show`: "new" or "all";
        `order`: "newest" or "oldest"; `q`: search words; `after`: the `next`
        value of the previous page.
        """
        tree = self._tree()
        scope = self._scope(query.get("stream", "all"), tree)
        after = None
        if query.get("after"):
            match = re.fullmatch(r"(-?\d+)\.(\d+)", query["after"])
            if not match:
                raise BadRequest("after is not valid")
            after = [int(match[1]), int(match[2])]
        limit = min(max(_int(query.get("limit", PAGE), "limit"), 1), MAX_PAGE)
        # Taken first: nothing newer than this can be on the page.
        max_id = self._store.max_id()
        ids, last = self._store.stream(
            **scope, unread=query.get("show") == "new", search=query.get("q", "").split(),
            oldest_first=query.get("order") == "oldest", after=after, limit=limit, max_id=max_id)
        return {"items": self._store.items(ids, self._bases(tree)),
                "next": f"{last[0]}.{last[1]}" if last else None,
                "max_id": max_id}

    def home(self, _query=None):
        """A few of the newest unread items for each feed with unread items."""
        tree = self._tree()
        found = self._store.newest_unread(self._scope("all", tree)["nodes"])
        items = self._store.items([i for ids in found.values() for i in ids], self._bases(tree))
        for item in items:
            del item["html"], item["text"], item["media"]
        return {"items": items}

    # Changing

    @staticmethod
    def _ids(body):
        ids = body.get("ids")
        if not isinstance(ids, list) or len(ids) > 10000:
            raise BadRequest("ids must be a list")
        return [_int(i, "ids") for i in ids]

    def mark(self, body):
        ids = self._ids(body)
        if body.get("read", True):
            self._main.iterate(self._native.mark_read(self._store.with_duplicates(ids)))
        else:
            self._main.iterate(self._native.mark_unread(ids))
        return self._tree()

    def mark_all(self, body):
        """Mark a stream read: only items up to `max_id`, i.e. ones that
        existed when the user's page was loaded, and older than `before`."""
        scope = self._scope(body.get("stream"), self._tree())
        ids = self._store.unread_ids(
            **scope, search=str(body.get("q") or "").split(),
            max_id=_int(body.get("max_id"), "max_id"),
            before=_int(body["before"], "before") if body.get("before") is not None else None)
        self._main.iterate(self._native.mark_read(self._store.with_duplicates(ids)))
        return self._tree()

    def star(self, body):
        self._main.call(self._native.star, _int(body.get("id"), "id"), bool(body.get("starred")))
        return {}

    def set_prefs(self, body):
        return self._prefs.update(body)

    def subscribe(self, body):
        url = _string(body.get("url"), "The address")
        url = re.sub(r"^feed:(//)?(?=https?:)", "", url, flags=re.I)
        url = re.sub(r"^feed:(//)?", "http://", url, flags=re.I)
        if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            url = "https://" + url
        # This check is essential: Liferea runs a source that starts with "|"
        # as a shell command, and reads local files for others.
        try:
            parts = urlsplit(url)
            valid = (parts.scheme.lower() in ("http", "https") and parts.port != 0
                     and re.fullmatch(r"[^\s|<>\"'\\^`{}%]+", parts.hostname or ""))
        except ValueError:
            valid = False
        if not valid or re.search(r"[\s\x00-\x1f]", url):
            raise BadRequest("that is not a web address")
        node_id = self._main.call(self._native.subscribe, url, body.get("folder"))
        return {"id": node_id, "tree": self._tree()}

    def rename(self, body):
        title = " ".join(_string(body.get("title"), "The name", 300).split())
        self._main.call(self._native.rename, _string(body.get("id"), "id"), title)
        return self._tree()

    def move(self, body):
        self._main.call(self._native.move, _string(body.get("id"), "id"), body.get("folder"))
        return self._tree()

    def unsubscribe(self, body):
        self._main.call(self._native.unsubscribe, _string(body.get("id"), "id"))
        return self._tree()

    def update(self, body):
        self._main.call(self._native.update, body.get("id"))
        return {}


GET = {"tree": Service.tree, "prefs": Service.prefs, "stream": Service.stream, "home": Service.home}
POST = {"mark": Service.mark, "mark-all": Service.mark_all, "star": Service.star,
        "prefs": Service.set_prefs, "subscribe": Service.subscribe, "rename": Service.rename,
        "move": Service.move, "unsubscribe": Service.unsubscribe, "update": Service.update}
USER_ERRORS = (BadRequest, NativeError)
