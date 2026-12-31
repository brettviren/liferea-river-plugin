# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""River: read your Liferea feeds in the browser, the Google Reader way.

This file ties the server in the liferea_river package to Liferea: starting
and stopping it with the plugin, and the plugin's preferences.
"""

import logging
import pathlib
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("PeasGtk", "1.0")
from gi.repository import GLib, GObject, Gtk, Liferea, PeasGtk

from liferea_river.config import Config, Prefs
from liferea_river.mainloop import MainLoop
from liferea_river.native import Native
from liferea_river.server import Server
from liferea_river.service import Service
from liferea_river.store import Store

log = logging.getLogger("liferea-river")
if not log.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

CONFIG_DIR = pathlib.Path(GLib.get_user_config_dir(), "liferea", "plugins", "river")
DATABASE = pathlib.Path(GLib.get_user_data_dir(), "liferea", "liferea.db")
FAVICONS = pathlib.Path(GLib.get_user_cache_dir(), "liferea", "favicons")


class River:
    """The running server, if any."""

    def __init__(self):
        self.path = CONFIG_DIR / "river.ini"
        self.config = Config()
        self.error = None
        self._server = self._store = self._main = None

    def start(self):
        """Never raises: a failure must not get in Liferea's way."""
        self.stop()
        self.error = None
        try:
            self.config = Config.load(self.path)
            if not self.path.exists():
                self.config.save(self.path)
            self._main = MainLoop()
            self._store = Store(DATABASE)
            service = Service(Native(), self._main, self._store, Prefs(CONFIG_DIR / "prefs.json"))
            self._server = Server(self.config, service, FAVICONS)
            self._server.start()
            log.info("serving on %s", self.config.url)
        except Exception as error:
            self.stop()
            self.error = str(error)
            log.error("not started: %s", error)

    def stop(self):
        if self._main:
            self._main.close()
        if self._server:
            self._server.stop()
        if self._store:
            self._store.close()
        self._server = self._store = self._main = None

    @property
    def running(self):
        return self._server is not None


river = River()


class RiverPlugin(GObject.Object, Liferea.ShellActivatable):
    __gtype_name__ = "RiverPlugin"

    object = GObject.Property(type=GObject.Object)
    shell = GObject.Property(type=Liferea.Shell)

    def do_activate(self):
        river.start()

    def do_deactivate(self):
        river.stop()


class RiverConfigure(GObject.Object, PeasGtk.Configurable):
    __gtype_name__ = "RiverConfigure"

    def do_create_configure_widget(self):
        grid = Gtk.Grid(row_spacing=6, column_spacing=12, margin=12)
        self._host = Gtk.Entry(text=river.config.host, hexpand=True)
        self._port = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self._port.set_value(river.config.port)
        self._password = Gtk.Entry(text=river.config.password, visibility=False,
                                   placeholder_text="none")
        self._status = Gtk.Label(xalign=0, wrap=True, max_width_chars=50)
        self._link = Gtk.LinkButton.new_with_label(river.config.url, "Open the web interface")
        apply = Gtk.Button(label="Apply and restart the server")
        apply.connect("clicked", self._apply)
        note = Gtk.Label(xalign=0, wrap=True, max_width_chars=50, label=(
            "127.0.0.1 is reachable from this computer only. Use 0.0.0.0 to read from other "
            "devices; this needs a password. The connection is not encrypted."))
        for row, (label, widget) in enumerate((("Listen on", self._host), ("Port", self._port),
                                               ("Password", self._password))):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        for row, widget in enumerate((note, apply, self._status, self._link), 3):
            grid.attach(widget, 0, row, 2, 1)
        self._show_status()
        grid.show_all()
        return grid

    def _apply(self, _button):
        config = Config(self._host.get_text().strip(), self._port.get_value_as_int(),
                        self._password.get_text().strip(), river.config.allowed_hosts)
        try:
            config.check()
        except ValueError as error:
            self._status.set_text(f"Not applied: {error}")
            return
        config.save(river.path)
        river.start()
        self._show_status()

    def _show_status(self):
        self._status.set_text("The server is running." if river.running
                              else f"The server is not running: {river.error or 'plugin disabled'}")
        self._link.set_uri(river.config.url)
        self._link.set_sensitive(river.running)
