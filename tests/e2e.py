#!/usr/bin/env -S uv run --script
# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# /// script
# dependencies = ["playwright"]
# ///
"""Browser tests of the web UI against a real Liferea.

Start one with a fresh profile first, and wait for its feeds to load:

    dev/run-isolated &
    tests/e2e.py [http://127.0.0.1:8981/ [GROUP]]

The groups (1, 2, 3) do not depend on each other. Each can have a Liferea of
its own, on another RIVER_PORT, and run at the same time.

Never point this at a Liferea you use: it marks items read, renames,
moves and removes subscriptions. Set SHOTS=DIR to keep screenshots.
"""

import json
import os
import re
import sys
import time
import traceback
import urllib.request

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8981/"
GROUP = sys.argv[2] if len(sys.argv) > 2 else None
SHOTS = os.environ.get("SHOTS")
FEED_URL = re.sub(r":(\d+)/$", lambda m: f":{int(m[1]) + 1}/", URL)
problems = []


def server(path):
    with urllib.request.urlopen(URL + "api/" + path) as r:
        return json.load(r)


def node(node_id, tree=None):
    tree = tree or server("tree")
    if tree["id"] == node_id:
        return tree
    return next(filter(None, (node(node_id, c) for c in tree["children"])), None)


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/{name}.png")


def visit(page, stream):
    page.goto(f"{URL}#{stream}")
    page.reload()
    page.wait_for_selector(".entry, #filler p")


def current(page):
    return page.evaluate("[...document.querySelectorAll('.entry')].findIndex(e => e.matches('.current'))")


def read_count(page):
    return page.locator(".entry.read").count()


def eventually(page, check, what, seconds=5):
    """Changes reach Liferea in batches, a moment after they show."""
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, what
        page.wait_for_timeout(100)     # unlike sleep() this lets the page's requests through


def test_hostile(page):
    visit(page, "node/hostile")
    expect(page.locator(".entry")).to_have_count(2)
    page.wait_for_timeout(500)
    assert page.evaluate("window.PWNED") is None, "feed script ran"
    content = page.locator(".entry .content").first
    assert content.locator("script, svg, form, input, style, iframe, [id], [class], [style], [onerror]").count() == 0
    assert page.locator('.entry a[href^="javascript"]').count() == 0
    assert content.get_by_text("relative link").get_attribute("href") == "https://hostile.example/relative/page"
    assert "end of hostile post" in content.inner_text()
    assert page.locator("#entries").count() == 1
    shot(page, "hostile")


def test_home(page):
    page.goto(URL)
    expect(page.locator(".box")).to_have_count(3)
    expect(page.locator("#places .row").nth(1)).to_contain_text("(78)")
    expect(page).to_have_title("Liferea River (78)")
    with page.expect_download() as download:
        page.get_by_role("link", name="Source code").click()
    assert download.value.suggested_filename == "liferea-river.tar.gz"
    shot(page, "home")


def test_scroll_marks_read(page):
    visit(page, "node/alphaaa")
    expect(page.locator(".entry")).to_have_count(20)
    assert read_count(page) == 0 and current(page) == -1, "loading alone must not mark anything"
    shot(page, "expanded")
    page.mouse.move(800, 500)
    page.mouse.wheel(0, 100)
    page.wait_for_timeout(150)
    assert current(page) == 0 and read_count(page) == 1
    page.mouse.wheel(0, 1500)
    page.wait_for_timeout(300)
    index = current(page)
    assert index >= 2 and read_count(page) == index + 1, "everything passed is read, nothing else"
    count = 61 - index - 1
    eventually(page, lambda: node("alphaaa")["unread"] == count, "Liferea did not get the change")
    expect(page.locator("#show-new")).to_have_text(f"{count} new items")
    page.wait_for_timeout(300)
    for node_id in ("alphaaa", "ftechaa", "vunread"):
        expect(page.locator(f'#tree .row:has(a[href="#node/{node_id}"]) .count')).to_have_text(
            f"({node(node_id)['unread']})")
    page.mouse.wheel(0, -3000)
    page.wait_for_timeout(200)
    assert current(page) == 0 and read_count(page) == index + 1
    shot(page, "scrolled")


def test_river_continues(page):
    visit(page, "node/alphaaa")
    page.mouse.move(800, 500)
    left = node("alphaaa")["unread"]
    for _ in range(80):
        if "reached the end" in page.locator("#filler").inner_text():
            break
        page.mouse.wheel(0, 2500)
        page.wait_for_timeout(60)
    page.mouse.wheel(0, 20000)
    assert page.locator(".entry").count() == left, "every unread item appeared exactly once"
    eventually(page, lambda: node("alphaaa")["unread"] == 0, "the last item can be scrolled past too")


def test_keys_expanded(page):
    visit(page, "node/betaaaa")
    page.keyboard.press("j")
    assert current(page) == 0 and read_count(page) == 1
    page.keyboard.press("j")
    page.keyboard.press("j")
    page.wait_for_timeout(200)
    assert current(page) == 2 and read_count(page) == 3
    top = page.evaluate("document.querySelector('.current').getBoundingClientRect().top"
                        " - document.querySelector('#scroll').getBoundingClientRect().top")
    assert 0 <= top < 12, f"j puts the item at the top, not at {top}"
    page.keyboard.press("k")
    page.wait_for_timeout(100)
    assert current(page) == 1
    # m makes it unread, and scrolling does not undo that
    page.keyboard.press("m")
    entry = page.locator(".entry").nth(1)
    expect(entry.locator("footer input")).to_be_checked()
    page.keyboard.press("j")
    page.keyboard.press("k")
    assert "read" not in entry.get_attribute("class").split()
    page.keyboard.press("m")
    assert "read" in entry.get_attribute("class").split()
    page.keyboard.press("s")
    expect(entry).to_have_class(re.compile("starred"))
    eventually(page, lambda: len(server("stream?stream=starred")["items"]) == 1, "not starred")
    page.keyboard.press("s")
    eventually(page, lambda: not server("stream?stream=starred")["items"], "still starred")


def test_space(page):
    visit(page, "node/betaaaa")
    page.keyboard.press("0")
    page.locator("#show-all").click()
    long = page.locator(".entry", has_text="Beta post 2")
    expect(long).to_have_count(1)
    index = long.evaluate("e => [...e.parentElement.children].indexOf(e)")
    for _ in range(index + 1):
        page.keyboard.press("j")
    assert current(page) == index
    presses = 0
    while current(page) == index and presses < 12:
        page.keyboard.press("Space")
        page.wait_for_timeout(60)
        presses += 1
    assert 2 <= presses < 12 and current(page) == index + 1, f"after {presses} presses at {current(page)}"
    page.keyboard.press("Shift+Space")
    page.wait_for_timeout(60)
    assert current(page) == index
    page.locator("#show-new").click()


def test_list_view(page):
    page.locator("#view-list").click()
    expect(page.locator("body")).to_have_class(re.compile("list-view"))
    page.locator("#show-all").click()
    expect(page.locator(".entry")).to_have_count(13)
    page.keyboard.press("n")
    page.keyboard.press("n")
    assert current(page) == 1 and page.locator(".entry.open").count() == 0
    page.keyboard.press("o")
    expect(page.locator(".entry.open .content")).to_be_visible()
    page.keyboard.press("j")
    assert current(page) == 2 and page.locator(".entry.open").count() == 1
    shot(page, "list")
    page.keyboard.press("Enter")
    assert page.locator(".entry.open").count() == 0
    page.locator(".entry .line").nth(4).click()
    assert current(page) == 4 and page.locator(".entry.open").count() == 1
    page.keyboard.press("1")
    expect(page.locator(".entry .card").first).to_be_visible()
    page.keyboard.press("2")
    page.reload()
    expect(page.locator("body")).to_have_class(re.compile("list-view"))    # remembered
    page.keyboard.press("1")


def test_video(page):
    visit(page, "node/videoaa")
    page.locator("button.player").click()
    assert page.locator("iframe.player").get_attribute("src").startswith("https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ")
    assert page.locator(".plain a").get_attribute("href") == "https://example.org/page"


def test_podcast(page):
    visit(page, "node/gammaaa")
    assert "Episode 1 — pilot" in page.locator(".card h2").inner_text()
    assert page.locator(".card h2 a").get_attribute("href") == "https://gamma.example/episode/1"
    expect(page.locator("audio")).to_have_attribute("src", "https://gamma.example/1.mp3")


def test_duplicates(page):
    visit(page, "all")
    page.locator("#show-all").click()
    page.wait_for_timeout(400)
    assert page.locator(".entry", has_text="Shared story").count() == 1
    page.locator("#show-new").click()


def test_search(page):
    page.keyboard.press("/")
    page.keyboard.type("exercitation beta")
    page.keyboard.press("Enter")
    expect(page.locator("#heading")).to_contain_text("Search results")
    expect(page.locator(".entry")).to_have_count(12)
    page.keyboard.press("/")
    page.keyboard.type("100%_no such")
    page.keyboard.press("Enter")
    expect(page.locator("#filler")).to_contain_text("No items match")


def test_jumping(page):
    page.keyboard.press("g")
    page.keyboard.press("s")
    expect(page.locator("#heading")).to_contain_text("Starred items")
    page.keyboard.press("g")
    page.keyboard.press("u")
    page.keyboard.type("gam pod")
    shot(page, "finder")
    page.keyboard.press("Enter")
    expect(page.locator("#heading")).to_contain_text("Gamma Podcast")
    page.keyboard.press("g")
    page.keyboard.press("h")
    expect(page.locator("#heading")).to_have_text("Home")
    page.keyboard.press("Shift+N")
    page.keyboard.press("Shift+N")
    page.keyboard.press("Shift+N")
    expect(page.locator(".row.cursor")).to_contain_text("Tech")
    page.keyboard.press("Shift+X")
    expect(page.locator('a[href="#node/alphaaa"]').first).to_be_hidden()
    page.keyboard.press("Shift+X")
    page.keyboard.press("Shift+O")
    expect(page.locator("#heading")).to_contain_text("Tech")
    page.keyboard.press("u")
    expect(page.locator("#nav")).to_be_hidden()
    page.keyboard.press("u")
    page.keyboard.press("?")
    expect(page.locator("dialog")).to_contain_text("Keyboard shortcuts")
    shot(page, "help")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)


def test_mark_all(page):
    visit(page, "node/fnewsaa")
    page.keyboard.press("j")
    page.keyboard.press("Shift+A")
    expect(page.locator("dialog")).to_contain_text("News")
    page.keyboard.press("Enter")
    expect(page.locator("#filler")).to_contain_text("has no new items")
    assert node("fnewsaa")["unread"] == 0
    page.locator("#filler button").click()
    expect(page.locator(".entry").first).to_be_visible()
    page.locator("#show-new").click()


def test_subscriptions(page):
    page.keyboard.press("a")
    page.locator("dialog input").fill(FEED_URL + "delta.xml")
    page.locator("dialog select").select_option(label="Tech / Nested")
    page.keyboard.press("Enter")
    expect(page.locator(".entry")).to_have_count(3, timeout=30000)
    row = page.locator("#tree .row", has_text="Delta Extra")
    expect(row).to_have_count(1)
    row.hover()
    row.locator(".more").click()
    shot(page, "menu")
    page.get_by_role("menuitem", name="Rename…").click()
    page.keyboard.type("Delta <i>new</i>")
    page.keyboard.press("Enter")
    row = page.locator("#tree .row", has_text="Delta <i>new</i>")
    expect(row).to_have_count(1)
    expect(page.locator("#heading")).to_contain_text("Delta <i>new</i>")
    row.hover()
    row.locator(".more").click()
    page.get_by_role("menuitem", name="Unsubscribe…").click()
    page.keyboard.press("Enter")
    expect(row).to_have_count(0)
    expect(page.locator("#heading")).to_have_text("Home")


def test_errors(page):
    page.keyboard.press("a")
    page.locator("dialog input").fill(FEED_URL + "alpha.xml")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("already subscribed")


def test_phone(page):
    page.set_viewport_size({"width": 390, "height": 800})
    visit(page, "node/alphaaa")
    page.locator("#show-all").click()
    page.wait_for_selector(".entry")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot(page, "phone")
    page.locator("#nav-toggle").click()
    expect(page.locator("#nav")).to_be_visible()


GROUPS = {
    "1": [test_hostile, test_home, test_scroll_marks_read, test_river_continues],
    "2": [test_keys_expanded, test_space, test_list_view, test_video, test_podcast, test_duplicates,
          test_search, test_jumping],
    "3": [test_mark_all, test_subscriptions, test_errors, test_phone],
}


def main():
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"))
        page = browser.new_page(viewport={"width": 1280, "height": 850})
        page.set_default_timeout(6000)
        expect.set_options(timeout=5000)
        # Everything but the server under test is unreachable.
        page.route(lambda url: not url.startswith(URL), lambda route: route.abort())
        page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        for test in [t for name, tests in GROUPS.items() if GROUP in (None, name) for t in tests]:
            try:
                test(page)
                print("ok    ", test.__name__)
            except Exception as error:
                failed += 1
                shot(page, f"failed-{test.__name__}")
                print("FAILED", test.__name__, type(error).__name__, str(error)[:600])
                print("       ", traceback.extract_tb(error.__traceback__)[1].line)
        browser.close()
    print(*problems, sep="\n")
    sys.exit(bool(failed or problems))


if __name__ == "__main__":
    main()
