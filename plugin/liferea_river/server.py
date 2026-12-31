# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The HTTP server.

Any web site the user visits can make their browser send requests here, so
being bound to a loopback address is not protection enough:

- the Host header must name this server, which defeats DNS rebinding;
- changes need a JSON body and an X-River header, which other sites cannot
  send without a CORS preflight that is never granted.

Feeds are hostile input as well. The browser sanitises them, and the
Content-Security-Policy keeps anything that slips through from running.
"""

import base64
import hmac
import http.server
import io
import ipaddress
import json
import logging
import pathlib
import re
import socket
import tarfile
import threading
from urllib.parse import parse_qsl, urlsplit

from . import service as api

log = logging.getLogger("liferea-river")

WEB = pathlib.Path(__file__).with_name("web")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}
MAX_BODY = 1 << 20
VIDEO_HOSTS = "https://www.youtube-nocookie.com https://player.vimeo.com"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src * data:; media-src *; manifest-src 'self'; "
       f"frame-src {VIDEO_HOSTS}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def source_archive():
    """This program as it is running here, as a gzipped tar file.

    The AGPL (section 13) entitles everyone who uses a modified version over
    the network to its source. There is no build step, so the installed files
    are that source, whatever was changed in them.
    """
    package = pathlib.Path(__file__).resolve().parent
    root = package.parent
    files = [*sorted(root.glob("liferea_river_plugin.*")), *sorted(package.rglob("*"))]
    # `make install` puts the licence next to the package, a checkout has it one up.
    files += [f for f in (root / "LICENSE", root.parent / "LICENSE") if f.is_file()][:1]
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for file in files:
            name = file.relative_to(root) if file.is_relative_to(root) else pathlib.Path(file.name)
            if file.is_file() and "__pycache__" not in name.parts:
                archive.add(file, f"liferea-river/{name}")
    return buffer.getvalue()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, config, service, favicons):
        config.check()
        self.config = config
        self.service = service
        self.favicons = pathlib.Path(favicons)
        self.files = {f.name: f for f in WEB.iterdir() if f.suffix in TYPES}
        self.address_family = socket.AF_INET6 if ":" in config.host else socket.AF_INET
        super().__init__((config.host, config.port), Handler)
        self._thread = threading.Thread(target=self.serve_forever, name="liferea-river",
                                        kwargs={"poll_interval": 0.2}, daemon=True)

    def server_bind(self):
        # The base class looks up our own name, which can block for long.
        http.server.socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        log.debug("connection from %s failed", client_address, exc_info=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self.shutdown()
        self.server_close()

    def accepts_host(self, header):
        try:
            name = urlsplit(f"//{header}").hostname or ""
        except ValueError:
            return False
        if name in ("localhost", self.config.host.lower(), *map(str.lower, self.config.allowed_hosts)):
            return True
        try:
            ipaddress.ip_address(name)
            return True     # an address cannot be rebound
        except ValueError:
            pass
        own = socket.gethostname().lower()
        return not self.config.is_loopback and name.split(".")[0] == own.split(".")[0]


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "liferea-river"
    sys_version = ""
    timeout = 120

    def log_message(self, format, *args):
        log.debug(format, *args)

    def _send(self, status, body, content_type, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in headers:
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8", "replace"),
                   "application/json", [("Cache-Control", "no-store")])

    def _refuse(self, status, message, headers=()):
        self.close_connection = True    # a request body may be left unread
        self._send(status, json.dumps({"error": message}).encode(), "application/json", headers)

    def _admitted(self):
        if not self.server.accepts_host(self.headers.get("Host", "")):
            self._refuse(403, "unknown host name, see allowed_hosts in the settings")
            return False
        password = self.server.config.password
        if password and not self._knows(password):
            self._refuse(401, "wrong password",
                         [("WWW-Authenticate", 'Basic realm="Liferea River", charset="UTF-8"')])
            return False
        return True

    def _knows(self, password):
        scheme, _, value = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            given = base64.b64decode(value).partition(b":")[2]
        except ValueError:
            return False
        return hmac.compare_digest(given, password.encode())

    def _call(self, method, argument):
        try:
            result = method(self.server.service, argument)
        except api.USER_ERRORS as error:
            self._json(400, {"error": str(error)})
        except Exception:
            log.exception("%s failed", self.path)
            self._json(500, {"error": "Liferea could not do that, see its log"})
        else:
            self._json(200, result)

    def do_GET(self):
        if not self._admitted():
            return
        url = urlsplit(self.path)
        if url.path.startswith("/api/"):
            method = api.GET.get(url.path[5:])
            if method:
                self._call(method, dict(parse_qsl(url.query)))
            else:
                self._json(404, {"error": "no such call"})
        elif url.path.startswith("/favicon/"):
            self._favicon(url.path[9:])
        elif url.path == "/source.tar.gz":
            self._send(200, source_archive(), "application/gzip", [("Cache-Control", "no-cache")])
        else:
            self._file(self.server.files.get(url.path[1:] or "index.html"), "no-cache")

    def _favicon(self, node_id):
        path = None
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", node_id):
            path = self.server.favicons / f"{node_id}.png"
        if not path or not path.is_file():
            path = self.server.files["feed.svg"]
        self._file(path, "max-age=3600")

    def _file(self, path, caching):
        try:
            body = path.read_bytes() if path else None
        except OSError:
            body = None
        if body is None:
            self._json(404, {"error": "not found"})
        else:
            self._send(200, body, TYPES[path.suffix], [("Cache-Control", caching)])

    def do_POST(self):
        if not self._admitted():
            return
        method = api.POST.get(urlsplit(self.path).path.removeprefix("/api/"))
        kind = self.headers.get("Content-Type", "").partition(";")[0].strip()
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not method:
            self._refuse(404, "no such call")
        elif kind != "application/json" or not self.headers.get("X-River"):
            self._refuse(403, "not a request of the web interface")
        elif not 0 <= length <= MAX_BODY:
            self._refuse(413, "bad request size")
        else:
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                body = None
            if isinstance(body, dict):
                self._call(method, body)
            else:
                self._json(400, {"error": "not a JSON object"})
