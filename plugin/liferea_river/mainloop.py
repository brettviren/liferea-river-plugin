# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runs work for other threads on the GTK main thread."""

import concurrent.futures
import time

from gi.repository import GLib

SLICE = 0.012       # seconds of long work per main loop iteration
TIMEOUT = 30


class MainLoop:
    def __init__(self):
        self._closed = False

    def close(self):
        self._closed = True

    def call(self, function, *args):
        """Run `function` on the main thread and return its result."""
        def step(future):
            future.set_result(function(*args))
            return False
        return self._submit(step, TIMEOUT)

    def iterate(self, generator, timeout=600):
        """Exhaust `generator` on the main thread without freezing the GUI."""
        def step(future):
            end = time.monotonic() + SLICE
            while time.monotonic() < end:
                try:
                    next(generator)
                except StopIteration:
                    future.set_result(None)
                    return False
            return True
        return self._submit(step, timeout)

    def _submit(self, step, timeout):
        future = concurrent.futures.Future()

        def callback():
            if self._closed:
                future.cancel()
                return False
            try:
                return step(future)
            except Exception as error:      # belongs to the waiting thread
                future.set_exception(error)
                return False

        GLib.idle_add(callback, priority=GLib.PRIORITY_DEFAULT)
        return future.result(timeout)
