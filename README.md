# River: a Google Reader for Liferea

A [Liferea](https://lzone.de/liferea/) plugin that serves a web interface to
your feeds, modelled on the late Google Reader. Liferea keeps fetching and
storing the feeds. What you read, star or subscribe to in the browser shows in
Liferea's own window at once, and the other way round.

- **River of news**: all items, a folder or a feed as one endless stream
- **Mark as read on scroll**, with "Keep unread" to hold on to an item
- **Reader's keyboard shortcuts**: `j`/`k`, `space`, `s`, `m`, `v`, `Shift+A`,
  `g` then `a`, …; press `?` for all of them
- Expanded and list views, new or all items, newest or oldest first, remembered
  for each stream
- Subscription list with folders, unread counts and Liferea's search folders
- Search, Home overview, mark all (or items older than a day, week…) as read
- Subscribe, rename, move to a folder, unsubscribe
- Podcast and video players; a layout for phones

Left out, as Liferea has nothing to back them: sharing, likes, comments, tags,
reading trends and "sort by magic".

## Installing

This needs Liferea 1.15 with Python plugin support. It was developed against
1.15.8 on Debian 13. Liferea 2 is not supported.

    make install

Restart Liferea, enable *River (web reader)* in its plugin list
(*Tools → Plugins*), and open <http://127.0.0.1:8980/>.

## Settings

The plugin's *Preferences* button has the address, port and password. They are
kept in `~/.config/liferea/plugins/river/river.ini`, which has one more setting,
`allowed_hosts`: names the server is reached by through a reverse proxy.

By default only your own computer can connect. To read on other devices, listen
on `0.0.0.0` and set a password; the server refuses to start without one. The
browser will ask for it, and any user name will do. The connection is not
encrypted, so beyond a network you trust put an HTTPS proxy, a VPN or an SSH
tunnel in between.

Preferences of the web interface itself (the gear) are in `prefs.json` next to
that file and shared by all your browsers.

If the page does not come up, start Liferea in a terminal and look for lines
starting with `liferea-river:`.

## How it works

| File in `plugin/liferea_river/` | |
|---|---|
| `store.py` | reads Liferea's SQLite database, strictly read-only |
| `native.py` | makes all changes, by calling Liferea's own C functions |
| `mainloop.py` | takes those calls from server threads to the GTK main thread |
| `service.py` | what the web interface can ask for |
| `server.py` | HTTP, and keeping other web sites out |
| `web/` | the interface: plain JavaScript modules, no build step |

Liferea's plugin API has no way to mark an item read. Its executable does
export the C functions its own window uses, so `native.py` calls those through
`ctypes`. That keeps counters, search folders, duplicates and the window right,
which writing to the database behind Liferea's back would not. The price is a
dependency on the internals of Liferea 1.15: at start the plugin compares its
idea of the data structures with Liferea's, and stays off if they differ.

Feeds are untrusted. `web/sanitize.js` rebuilds their HTML from a list of
harmless elements, and a Content-Security-Policy blocks scripts that are not
part of the interface.

## Testing

    make test                    # needs neither Liferea nor a display
    dev/run-isolated &           # Liferea with made-up feeds and its own profile
    tests/e2e.py                 # drives Chromium against it; needs uv

`dev/run-isolated` leaves your own Liferea alone, even while it is running.

## License

Copyright © 2026 Brett Viren

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU Affero General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version. It comes without any warranty. See [LICENSE](LICENSE).

If you change it and let others use it over a network, the license requires you
to offer them your changed source. The *Source code* link below the subscription
list does that: it downloads the plugin's files as they are installed. Keep the
link, and keep the notice next to it.
