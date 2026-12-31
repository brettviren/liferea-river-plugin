# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Calls into the running Liferea process.

The API Liferea publishes to plugins cannot look up feed list nodes or change
an item's state. The C functions its own GUI uses for that are exported by the
executable though, and a plugin lives in that process, so they are called here
with ctypes. Going through them, rather than writing to the database, keeps
Liferea's counters, search folders, duplicate handling and synchronised
accounts right, and updates its window as well.

Nothing in Liferea is thread safe: every method must run on the GTK main
thread. See `mainloop.py`.

The structures mirror Liferea 1.15 (src/node.h, node_type.h, item.h).
`Native.__init__` compares them with what Liferea's accessor functions return,
and refuses to work if they disagree.
"""

import ctypes
from ctypes import POINTER, c_char_p, c_int, c_int64, c_uint, c_ulong, c_void_p

FEED_REQ_PRIORITY_HIGH = 1 << 3

NODE_CAPABILITY_ADD_CHILDS = 1 << 1


class NativeError(Exception):
    """Liferea cannot do what was asked. The message is meant for the user."""


class _GSList(ctypes.Structure):
    pass


_GSList._fields_ = [("data", c_void_p), ("next", POINTER(_GSList))]


class _NodeType(ctypes.Structure):
    _fields_ = [("capabilities", c_ulong), ("id", c_char_p)]


class _Node(ctypes.Structure):
    _fields_ = [
        ("data", c_void_p), ("subscription", c_void_p), ("type", POINTER(_NodeType)),
        ("source", c_void_p), ("iconFile", c_void_p), ("parent", c_void_p),
        ("children", POINTER(_GSList)), ("id", c_void_p),
        ("itemCount", c_uint), ("unreadCount", c_uint), ("popupCount", c_uint), ("newCount", c_uint),
        ("title", c_void_p), ("icon", c_void_p), ("available", c_int), ("expanded", c_int)]


class _Item(ctypes.Structure):
    _fields_ = [
        # GObject
        ("g_class", c_void_p), ("ref_count", c_uint), ("qdata", c_void_p),
        ("id", c_ulong),
        ("readStatus", c_int), ("popupStatus", c_int), ("updateStatus", c_int),
        ("flagStatus", c_int), ("hasEnclosure", c_int), ("isHidden", c_int),
        ("title", c_void_p), ("source", c_void_p), ("sourceId", c_void_p),
        ("validGuid", c_int), ("validTime", c_int),
        ("description", c_void_p), ("metadata", c_void_p), ("tmpdata", c_void_p), ("time", c_int64),
        ("commentFeedId", c_void_p), ("parentItemId", c_ulong), ("isComment", c_int),
        ("nodeId", c_void_p)]


# name: (result, *arguments). Pointers to Liferea's structures are c_void_p.
_FUNCTIONS = {
    "db_item_state_update": (None, c_void_p),
    "feed_list_view_update_node": (None, c_char_p),
    "feedlist_add_subscription": (None, c_char_p, c_char_p, c_void_p, c_int),
    "feedlist_find_node": (c_void_p, c_void_p, c_int, c_char_p),
    "feedlist_get_root": (c_void_p,),
    "feedlist_remove_node": (None, c_void_p),
    "feedlist_schedule_save": (None,),
    "g_object_unref": (None, c_void_p),
    "item_get_description": (c_void_p, c_void_p),
    "item_get_id": (c_void_p, c_void_p),
    "item_get_source": (c_void_p, c_void_p),
    "item_get_title": (c_void_p, c_void_p),
    "item_load": (c_void_p, c_ulong),
    "item_new": (c_void_p,),
    "item_set_description": (None, c_void_p, c_char_p),
    "item_set_flag_state": (None, c_void_p, c_int),
    "item_set_id": (None, c_void_p, c_char_p),
    "item_set_read_state": (None, c_void_p, c_int),
    "item_set_source": (None, c_void_p, c_char_p),
    "item_set_title": (None, c_void_p, c_char_p),
    "itemlist_update_item": (None, c_void_p),
    "node_get_base_url": (c_char_p, c_void_p),
    "node_get_id": (c_void_p, c_void_p),
    "node_get_title": (c_void_p, c_void_p),
    "node_is_ancestor": (c_int, c_void_p, c_void_p),
    "node_is_used_id": (c_void_p, c_char_p),
    "node_reparent": (None, c_void_p, c_void_p),
    "node_set_title": (None, c_void_p, c_char_p),
    "node_source_add_subscription": (c_void_p, c_void_p, c_void_p),
    "node_update_counters": (None, c_void_p),
    "node_update_subscription": (None, c_void_p, c_void_p),
    "subscription_new": (c_void_p, c_char_p, c_char_p, c_void_p),
    "vfolder_foreach": (None, c_void_p),
}
_NODE_BY_URL = 0


def _text(pointer):
    return ctypes.string_at(pointer).decode("utf-8", "replace") if pointer else ""


def _node(pointer):
    return _Node.from_address(pointer)


def _children(node):
    link = node.children
    while link:
        yield link.contents.data
        link = link.contents.next


class Native:
    def __init__(self):
        lib = ctypes.CDLL(None)
        missing = []
        for name, (result, *args) in _FUNCTIONS.items():
            try:
                function = getattr(lib, name)
            except AttributeError:
                missing.append(name)
                continue
            function.restype = result
            function.argtypes = args
        if missing:
            raise NativeError("this version of Liferea is not supported, it lacks "
                              + ", ".join(missing))
        self._lib = lib
        self._check_layout()

    def _check_layout(self):
        # Only addresses are compared, so a wrong layout cannot crash us here.
        lib = self._lib
        root = lib.feedlist_get_root()
        if not root:
            raise NativeError("Liferea has no feed list yet")
        ok = (_node(root).id == lib.node_get_id(root)
              and _node(root).title == lib.node_get_title(root)
              and _node(root).parent is None)
        item = lib.item_new()
        try:
            for field, setter, getter in (
                    ("title", lib.item_set_title, lib.item_get_title),
                    ("source", lib.item_set_source, lib.item_get_source),
                    ("sourceId", lib.item_set_id, lib.item_get_id),
                    ("description", lib.item_set_description, lib.item_get_description)):
                setter(item, b"https://example.org/")
                ok = ok and getter(item) and getattr(_Item.from_address(item), field) == getter(item)
        finally:
            lib.g_object_unref(item)
        if not ok:
            raise NativeError("this version of Liferea is not supported, "
                              "its internal data layout differs from version 1.15")

    # Feed list

    def tree(self):
        """The feed list as nested dicts, in display order."""
        return self._describe(self._lib.feedlist_get_root())

    def _describe(self, pointer):
        node = _node(pointer)
        kind = node.type.contents.id.decode()
        if kind not in ("root", "folder", "vfolder", "newsbin"):
            # Accounts (TinyTinyRSS etc.) hold feeds the way folders do.
            kind = "folder" if kind == "node_source" or node.children else "feed"
        url = self._lib.node_get_base_url(pointer) if kind == "feed" else None
        return {
            "id": _text(node.id),
            "type": kind,
            "title": _text(node.title),
            "unread": node.unreadCount,
            "url": url.decode("utf-8", "replace") if url else None,
            "ok": bool(node.available),
            # Feeds of synchronised accounts are managed by their account.
            "local": node.source == _node(self._lib.feedlist_get_root()).source,
            "children": [self._describe(child) for child in _children(node)],
        }

    def _find(self, node_id):
        pointer = self._lib.node_is_used_id(node_id.encode())
        if not pointer:
            raise NativeError("that subscription does not exist any more")
        return pointer

    def _find_local(self, node_id):
        pointer = self._find(node_id)
        root = self._lib.feedlist_get_root()
        if pointer == root or _node(pointer).source != _node(root).source:
            raise NativeError("this can only be changed in Liferea itself")
        return pointer

    def _find_folder(self, folder_id):
        if not folder_id:
            return self._lib.feedlist_get_root()
        folder = self._find_local(folder_id)
        if not _node(folder).type.contents.capabilities & NODE_CAPABILITY_ADD_CHILDS:
            raise NativeError("that is not a folder")
        return folder

    def subscribe(self, url, folder_id=None):
        """Add a feed, and return its node id. The caller has validated `url`."""
        lib = self._lib
        root = lib.feedlist_get_root()
        folder = self._find_folder(folder_id)
        if lib.feedlist_find_node(root, _NODE_BY_URL, url.encode()):
            raise NativeError("you are already subscribed to this feed")
        pointer = lib.node_source_add_subscription(root, lib.subscription_new(url.encode(), None, None))
        if not pointer:
            raise NativeError("Liferea did not accept the subscription")
        # Liferea files it next to whatever is selected in its window.
        self._reparent(pointer, folder)
        return _text(_node(pointer).id)

    def move(self, node_id, folder_id=None):
        node, folder = self._find_local(node_id), self._find_folder(folder_id)
        if node == folder or self._lib.node_is_ancestor(node, folder):
            raise NativeError("a folder cannot be moved into itself")
        self._reparent(node, folder)

    def _reparent(self, node, folder):
        old = _node(node).parent
        if old == folder:
            return
        self._lib.node_reparent(node, folder)
        self._lib.node_update_counters(old)
        self._lib.node_update_counters(folder)
        self._lib.feedlist_schedule_save()

    def rename(self, node_id, title):
        node = self._find_local(node_id)
        self._lib.node_set_title(node, title.encode())
        self._lib.feed_list_view_update_node(node_id.encode())
        self._lib.feedlist_schedule_save()

    def unsubscribe(self, node_id):
        node = self._find_local(node_id)
        if not _node(node).subscription or _node(node).children:
            raise NativeError("only feeds can be unsubscribed from here")
        self._lib.feedlist_remove_node(node)

    def update(self, node_id=None):
        """Have Liferea fetch a feed, a folder of feeds, or everything."""
        node = self._find(node_id) if node_id else self._lib.feedlist_get_root()
        for pointer in ([node] if node_id else list(_children(_node(node)))):
            self._lib.node_update_subscription(pointer, FEED_REQ_PRIORITY_HIGH)

    # Items

    def star(self, item_id, state):
        item = self._lib.item_load(item_id)
        if not item:
            raise NativeError("that item does not exist any more")
        try:
            if self._item_node(item):
                self._lib.item_set_flag_state(item, state)
        finally:
            self._lib.g_object_unref(item)

    def _item_node(self, item):
        node_id = _Item.from_address(item).nodeId
        return self._lib.node_is_used_id(ctypes.string_at(node_id)) if node_id else None

    def mark_unread(self, item_ids):
        """Generator, one step per item. Liferea includes the duplicates."""
        for item_id in item_ids:
            item = self._lib.item_load(item_id)
            if item:
                try:
                    if self._item_node(item):
                        self._lib.item_set_read_state(item, 0)
                finally:
                    self._lib.g_object_unref(item)
            yield

    def mark_read(self, item_ids):
        """Generator, one step per item. `item_ids` must include duplicates.

        This is Liferea's item_read_state_changed(), except that the counters
        are brought up to date once at the end. Liferea does it for every
        single item, and as that means counting the contents of each search
        folder, marking thousands of items read would take minutes.
        """
        lib = self._lib
        local = _node(lib.feedlist_get_root()).source
        changed = set()
        try:
            for item_id in item_ids:
                item = lib.item_load(item_id)
                if item:
                    try:
                        self._mark_item_read(item, local, changed)
                    finally:
                        lib.g_object_unref(item)
                yield
        finally:
            for node_id in changed:
                node = lib.node_is_used_id(node_id)
                if node:
                    lib.node_update_counters(node)
            if changed:
                lib.vfolder_foreach(ctypes.cast(lib.node_update_counters, c_void_p))

    def _mark_item_read(self, item, local, changed):
        lib = self._lib
        fields = _Item.from_address(item)
        node = self._item_node(item)
        if not node or (fields.readStatus and not fields.updateStatus):
            return
        if _node(node).source != local:
            lib.item_set_read_state(item, 1)    # has to be sent to the account
            return
        fields.readStatus = 1
        fields.updateStatus = 0
        lib.db_item_state_update(item)
        lib.itemlist_update_item(item)
        changed.add(ctypes.string_at(fields.nodeId))
