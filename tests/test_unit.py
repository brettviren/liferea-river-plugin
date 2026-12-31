# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests that need neither Liferea nor GTK: python3 -m unittest discover tests"""

import base64
import http.client
import io
import json
import pathlib
import sqlite3
import stat
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "plugin"))

from liferea_river.config import Config, Prefs
from liferea_river.native import NativeError
from liferea_river.server import Server
from liferea_river.service import BadRequest, Service
from liferea_river.store import Store, plain_text, title_text, web_url

SCHEMA = """
CREATE TABLE info (name TEXT, value TEXT, PRIMARY KEY (name));
INSERT INTO info VALUES ('schemaVersion', '10');
CREATE TABLE items (item_id INTEGER, parent_item_id INTEGER, node_id TEXT, parent_node_id TEXT,
  title TEXT, read INTEGER, updated INTEGER, popup INTEGER, marked INTEGER, source TEXT, source_id TEXT,
  valid_guid INTEGER, description TEXT, date INTEGER, comment_feed_id TEXT, comment INTEGER, PRIMARY KEY (item_id));
CREATE TABLE metadata (item_id INTEGER, nr INTEGER, key TEXT, value TEXT, PRIMARY KEY (item_id, nr));
CREATE TABLE search_folder_items (node_id STRING, parent_node_id STRING, item_id INTEGER, PRIMARY KEY (node_id, item_id));
"""


def feed(node_id, **more):
    return {"id": node_id, "type": "feed", "title": node_id, "unread": 0, "url": f"https://{node_id}.example/",
            "ok": True, "local": True, "children": [], **more}


class FakeNative:
    def __init__(self):
        self.calls = []

    def tree(self):
        folder = feed("folder", type="folder", children=[feed("a"), feed("b")])
        return feed("root", type="root", children=[folder, feed("c"), feed("search", type="vfolder")])

    def mark_read(self, ids):
        self.calls.append(("read", sorted(ids)))
        yield

    def mark_unread(self, ids):
        self.calls.append(("unread", sorted(ids)))
        yield

    def subscribe(self, url, folder):
        self.calls.append(("subscribe", url, folder))
        return "new"

    def rename(self, node_id, title):
        raise NativeError("no such thing")

    def update(self, node_id):
        raise RuntimeError("secret detail")


class FakeMain:
    def call(self, function, *args):
        return function(*args)

    def iterate(self, generator):
        for _ in generator:
            pass


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        db = sqlite3.connect(self.dir / "liferea.db")
        db.executescript(SCHEMA)
        # id, node, read, marked, date, comment, guid
        for i, node, read, marked, date, comment, guid in [
                (1, "a", 0, 0, 100, 0, "g1"), (2, "a", 1, 1, 200, 0, "g2"), (3, "b", 0, 0, 200, 0, "g3"),
                (4, "c", 0, 0, 300, 0, "g1"), (5, "comments", 0, 0, 400, 1, "g5"), (6, "gone", 0, 0, 500, 0, "g6"),
                (7, "c", 0, 0, 200, 0, "g7")]:
            db.execute("INSERT INTO items VALUES (?,0,?,?,?,?,0,0,?,?,?,1,?,?,NULL,?)",
                       (i, node, node, f"Title {i}", read, marked, f"/p/{i}", guid, f"<p>text {i} 50%</p>", date, comment))
        db.execute("INSERT INTO search_folder_items VALUES ('search', 'c', 4)")
        db.executemany("INSERT INTO metadata VALUES (4, ?, ?, ?)", [
            (0, "author", 'Ann (<a href="x">Website</a>)'), (1, "enclosure", "enc:0:audio/mpeg:12:https://x.example/a:b.mp3"),
            (2, "enclosure", "enc:0:audio/mpeg:12:javascript:alert(1)")])
        db.commit()
        db.close()
        self.store = Store(self.dir / "liferea.db")
        self.addCleanup(self.store.close)
        self.native = FakeNative()
        self.service = Service(self.native, FakeMain(), self.store, Prefs(self.dir / "conf" / "prefs.json"))

    def ids(self, **query):
        return [item["id"] for item in self.service.stream(query)["items"]]


class StreamTest(Case):
    def test_scopes(self):
        self.assertEqual(self.ids(stream="all"), [4, 7, 3, 2, 1])     # no comments, no orphans
        self.assertEqual(self.ids(stream="node/folder"), [3, 2, 1])
        self.assertEqual(self.ids(stream="node/search"), [4])
        self.assertEqual(self.ids(stream="starred"), [2])
        self.assertEqual(self.ids(stream="node/folder", show="new", order="oldest"), [1, 3])
        for bad in ("node/nope", "bogus", "node/"):
            with self.assertRaises(BadRequest):
                self.ids(stream=bad)

    def test_paging_covers_equal_dates(self):
        for order in ("newest", "oldest"):
            seen, after = [], ""
            while after is not None:
                page = self.service.stream({"stream": "all", "limit": "1", "order": order, "after": after})
                seen += [i["id"] for i in page["items"]]
                after = page["next"]
            self.assertEqual(seen, [4, 7, 3, 2, 1] if order == "newest" else [1, 2, 3, 7, 4])

    def test_search_takes_wildcards_literally(self):
        self.assertEqual(self.ids(q="title 3"), [3])
        self.assertEqual(len(self.ids(q="50%")), 5)
        self.assertEqual(self.ids(q="t%3"), [])
        self.assertEqual(self.ids(q="T_tle"), [])

    def test_item(self):
        item = self.service.stream({"stream": "node/search"})["items"][0]
        self.assertEqual(item["link"], "https://c.example/p/4")
        self.assertEqual(item["author"], "Ann")
        self.assertEqual(item["media"], [{"url": "https://x.example/a:b.mp3", "mime": "audio/mpeg"}])
        self.assertEqual(item["snippet"], "text 4 50%")

    def test_text(self):
        self.assertEqual(title_text("a &#x2014; <em>b</em> &amp; c<d x&notify"), "a — b & c<d x&notify")
        self.assertEqual(plain_text("<style>x{}</style><p>a</p><p>1 < 2</p><script>bad"), "a 1 < 2")
        self.assertIsNone(web_url("javascript:alert(1)", "https://x.example/"))
        self.assertIsNone(web_url("http://[bad"))


class ChangeTest(Case):
    def test_mark_includes_copies(self):
        self.service.mark({"ids": [1]})
        self.service.mark({"ids": [2], "read": False})
        self.assertEqual(self.native.calls, [("read", [1, 4]), ("unread", [2])])

    def test_mark_all_is_limited(self):
        self.service.mark_all({"stream": "all", "max_id": 3})
        self.service.mark_all({"stream": "all", "max_id": 9, "before": 200})
        self.service.mark_all({"stream": "node/folder", "max_id": 9})
        self.assertEqual(self.native.calls, [("read", [1, 3, 4]), ("read", [1, 4]), ("read", [1, 3, 4])])
        with self.assertRaises(BadRequest):
            self.service.mark_all({"stream": "all"})

    def test_subscribe_allows_web_addresses_only(self):
        for url in ("|rm -rf /", "| id", "file:///etc/passwd", "/etc/passwd", "javascript:x", "https://", "ftp://x.example",
                    "https://x.example/ |id", "https://x.example/\nfoo", "", None, 5, "feed:|id", "http://[x"):
            with self.subTest(url), self.assertRaises(BadRequest):
                self.service.subscribe({"url": url})
        for url, expected in (("x.example/feed", "https://x.example/feed"), ("feed://x.example/f", "http://x.example/f"),
                              ("feed:https://x.example/f", "https://x.example/f"), (" http://x.example:81/ ", "http://x.example:81/")):
            self.service.subscribe({"url": url})
            self.assertEqual(self.native.calls[-1], ("subscribe", expected, None))

    def test_prefs(self):
        self.service.set_prefs({"view": "list", "collapsed": {"x": True}})
        self.service.set_prefs({"collapsed": {"y": True, "x": None}, "view": None})
        self.assertEqual(self.service.prefs(), {"collapsed": {"y": True}})


class ConfigTest(Case):
    def test_round_trip(self):
        config = Config("0.0.0.0", 1234, "50% = ;#pass", ("rss.example", "b"))
        path = self.dir / "new" / "river.ini"
        config.save(path)
        self.assertEqual(Config.load(path), config)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(Config.load(self.dir / "missing.ini"), Config())

    def test_network_needs_password(self):
        for host in ("0.0.0.0", "::", "192.168.1.2", "somehost"):
            with self.subTest(host), self.assertRaises(ValueError):
                Config(host).check()
            Config(host, password="x").check()
        for host in ("127.0.0.1", "::1", "localhost"):
            Config(host).check()


class ServerTest(Case):
    def serve(self, **config):
        config = Config(port=1, **config)
        config.port = 0         # any free one; check() would refuse that
        config.check = lambda: None
        (self.dir / "abc.png").write_bytes(b"icon")
        server = Server(config, self.service, self.dir)
        server.start()
        self.addCleanup(server.stop)
        self.port = server.server_port

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        return response.status, response.read(), response

    def post(self, call, body, **headers):
        return self.ask("POST", f"/api/{call}", json.dumps(body),
                        **{"Content_Type": "application/json", "X_River": "1", **headers})

    def test_files(self):
        self.serve()
        status, body, response = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Liferea", body)
        self.assertIn("script-src 'self';", response.headers["Content-Security-Policy"])
        self.assertEqual(self.ask("GET", "/favicon/abc")[1], b"icon")
        self.assertIn(b"<svg", self.ask("GET", "/favicon/../abc")[1])
        for path in ("/../config.py", "/%2e%2e/config.py", "/nope", "/api/nope", "/web/index.html"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_source_is_offered(self):
        self.serve()
        self.assertIn(b'href="source.tar.gz"', self.ask("GET", "/")[1])
        status, body, _ = self.ask("GET", "/source.tar.gz")
        self.assertEqual(status, 200)
        with tarfile.open(fileobj=io.BytesIO(body)) as archive:
            names = archive.getnames()
            licence = archive.extractfile("liferea-river/LICENSE").read()
        self.assertIn(b"AFFERO GENERAL PUBLIC LICENSE", licence)
        package = pathlib.Path(__file__).parents[1] / "plugin"
        self.assertEqual(sorted(names), sorted(["liferea-river/LICENSE"] + [
            f"liferea-river/{f.relative_to(package)}" for f in package.rglob("*")
            if f.is_file() and "__pycache__" not in f.parts]))

    def test_other_sites_are_kept_out(self):
        self.serve()
        self.assertEqual(self.ask("GET", "/api/tree", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/tree", Host="localhost:99")[0], 200)
        self.assertEqual(self.post("mark", {"ids": [1]}, Host="evil.example")[0], 403)
        self.assertEqual(self.post("mark", {"ids": [1]}, Content_Type="text/plain")[0], 403)
        self.assertEqual(self.ask("POST", "/api/mark", '{"ids": [1]}', Content_Type="application/json")[0], 403)
        self.assertEqual(self.native.calls, [])
        self.assertEqual(self.post("mark", {"ids": [1]})[0], 200)

    def test_bad_requests(self):
        self.serve()
        self.assertEqual(self.post("mark", {"ids": ["x"]})[0], 400)
        self.assertEqual(self.post("mark", [])[0], 400)
        self.assertEqual(self.post("nope", {})[0], 404)
        self.assertEqual(json.loads(self.post("rename", {"id": "a", "title": "x"})[1]), {"error": "no such thing"})
        with self.assertLogs("liferea-river"):
            status, body, _ = self.post("update", {})
        self.assertEqual(status, 500)
        self.assertNotIn(b"secret", body)

    def test_password(self):
        self.serve(password="pä:ss", allowed_hosts=("rss.example",))
        good = "Basic " + base64.b64encode("me:pä:ss".encode()).decode()
        for wrong in ({}, {"Authorization": "Basic !"}, {"Authorization": "Basic " + base64.b64encode(b"me:x").decode()}):
            for path in ("/", "/api/tree", "/favicon/abc"):
                self.assertEqual(self.ask("GET", path, **wrong)[0], 401)
        self.assertEqual(self.ask("GET", "/api/tree", Authorization=good, Host="rss.example")[0], 200)
        self.assertEqual(self.post("mark", {"ids": [1]})[0], 401)


if __name__ == "__main__":
    unittest.main()
