# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Server settings (an INI file) and the web UI's preferences (a JSON file)."""

import configparser
import dataclasses
import ipaddress
import json
import os
import pathlib
import threading

SECTION = "server"
DEFAULT_PORT = 8980


def _write_private(path, text):
    """Replace `path` atomically with a file only the user can read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


@dataclasses.dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    password: str = ""
    # Extra names the server may be addressed by, e.g. behind a reverse proxy.
    allowed_hosts: tuple = ()

    @classmethod
    def load(cls, path):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(path, encoding="utf-8")
        s = cp[SECTION] if cp.has_section(SECTION) else {}
        return cls(host=s.get("host", cls.host).strip() or cls.host,
                   port=int(s.get("port", cls.port)),
                   password=s.get("password", ""),
                   allowed_hosts=tuple(s.get("allowed_hosts", "").replace(",", " ").split()))

    def save(self, path):
        _write_private(pathlib.Path(path), f"""[{SECTION}]
# Anything but a loopback address needs a password.
host = {self.host}
port = {self.port}
password = {self.password}
# Extra host names the server is reached by, e.g. behind a reverse proxy.
allowed_hosts = {" ".join(self.allowed_hosts)}
""")

    @property
    def is_loopback(self):
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False

    def check(self):
        """Raise ValueError for settings that must not be served."""
        if not 1 <= self.port <= 65535:
            raise ValueError(f"port {self.port} is out of range")
        if not self.is_loopback and not self.password:
            raise ValueError(f"listening on {self.host} exposes your feeds to the network: "
                             "set a password first")

    @property
    def url(self):
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(self.host, self.host)
        return f"http://{f'[{host}]' if ':' in host else host}:{self.port}/"


class Prefs:
    """Web UI preferences, shared by every browser that connects."""

    def __init__(self, path):
        self._path = pathlib.Path(path)
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            return self._read()

    def _read(self):
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def update(self, changes):
        """Merge `changes` one level deep; a null value removes its key."""
        with self._lock:
            data = self._read()
            for key, value in changes.items():
                if isinstance(value, dict):
                    old = data.get(key)
                    merged = {**(old if isinstance(old, dict) else {}), **value}
                    data[key] = {k: v for k, v in merged.items() if v is not None}
                elif value is None:
                    data.pop(key, None)
                else:
                    data[key] = value
            _write_private(self._path, json.dumps(data, indent=1, sort_keys=True))
            return data
