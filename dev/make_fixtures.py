#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brett Viren
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Write a set of synthetic feeds, plus an OPML feed list naming them.

    make_fixtures.py OUTDIR BASEURL

The feeds cover what the web UI has to cope with: plain posts, very long and
very short posts, hostile markup, YouTube entries, podcasts, relative links and
the same GUID showing up in two feeds.
"""
import datetime
import email.utils
import pathlib
import sys
from xml.sax.saxutils import escape, quoteattr

LOREM = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor "
         "incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud "
         "exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. ")

HOSTILE = """
<p id="entries" class="current" style="position:fixed;top:0">Hostile post</p>
<script>window.PWNED = 1</script>
<img src="x" onerror="window.PWNED = 2">
<a href="javascript:window.PWNED=3">bad link</a>
<a href="/relative/page">relative link</a>
<iframe src="https://evil.example/"></iframe>
<svg><script>window.PWNED = 4</script></svg>
<form action="/api/mark-all"><input name="x"><button>go</button></form>
<math><mtext><table><mglyph><style><!--</style><img title="--&gt;&lt;img src=x onerror=window.PWNED=5&gt;">
<p>end of hostile post</p>
"""


def rss(title, link, items):
    now = datetime.datetime.now(datetime.timezone.utc)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0"><channel>',
           f"<title>{escape(title)}</title><link>{link}</link><description>{escape(title)}</description>"]
    for it in items:
        date = email.utils.format_datetime(now - datetime.timedelta(hours=it["age"]))
        out.append(
            f"<item><title>{escape(it['title'])}</title><link>{escape(it['link'])}</link>"
            f"<guid isPermaLink=\"false\">{escape(it['guid'])}</guid><pubDate>{date}</pubDate>"
            f"<author>{escape(it.get('author', 'A. Writer'))}</author>"
            f"<description>{escape(it['body'])}</description>{it.get('extra', '')}</item>")
    out.append("</channel></rss>")
    return "\n".join(out)


def posts(slug, count, start_age, step, paragraphs):
    site = f"https://{slug}.example"
    return [dict(title=f"{slug.title()} post {n}", link=f"{site}/{n}", guid=f"{slug}-{n}",
                 age=start_age + n * step,
                 body="".join(f"<p>{LOREM * 2}</p>" for _ in range(paragraphs(n))))
            for n in range(1, count + 1)]


def youtube():
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
<id>yt:channel:test</id><title>Video Channel</title><link rel="alternate" href="https://www.youtube.com/channel/test"/>
<author><name>Video Channel</name><uri>https://www.youtube.com/channel/test</uri></author>
<entry><id>yt:video:aqz-KE-bpKQ</id><title>A video entry</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=aqz-KE-bpKQ"/>
<author><name>Video Channel</name><uri>https://www.youtube.com/channel/test</uri></author>
<published>{now}</published><updated>{now}</updated>
<media:group><media:title>A video entry</media:title>
<media:thumbnail url="https://i4.ytimg.com/vi/aqz-KE-bpKQ/hqdefault.jpg" width="480" height="360"/>
<media:description>First line of the description.
See https://example.org/page for more.</media:description></media:group></entry></feed>"""


def main():
    out = pathlib.Path(sys.argv[1])
    base = sys.argv[2].rstrip("/")
    out.mkdir(parents=True, exist_ok=True)
    shared = dict(title="Shared story", link="https://shared.example/1", guid="shared-story-1",
                  age=3, body=f"<p>{LOREM}</p>")
    feeds = {
        "alpha": rss("Alpha Blog", "https://alpha.example/",
                     posts("alpha", 60, 1, 5, lambda n: n % 4 + 1) + [shared]),
        "beta": rss("Beta & Sons News", "https://beta.example/",
                    posts("beta", 12, 2, 9, lambda n: 9 if n == 2 else 1) + [shared]),
        "gamma": rss("Gamma Podcast", "https://gamma.example/", [
            dict(title="Episode 1 &#x2014; <em>pilot</em>", link="/episode/1", guid="gamma-1", age=4,
                 body="<p>Listen in.</p>",
                 extra='<enclosure url="https://gamma.example/1.mp3" type="audio/mpeg" length="1234567"/>')]),
        "hostile": rss("Hostile Feed", "https://hostile.example/", [
            dict(title="<script>window.PWNED=6</script> & \"friends\"", link="https://hostile.example/a",
                 guid="hostile-1", age=0.5, body=HOSTILE),
            dict(title="Javascript permalink", link="javascript:window.PWNED=7", guid="hostile-2",
                 age=0.6, body="<p>nothing</p>")]),
        "video": youtube(),
        # Not in the feed list, for trying out "Subscribe".
        "delta": rss("Delta Extra", "https://delta.example/", posts("delta", 3, 1, 1, lambda n: 1)),
    }
    for name, text in feeds.items():
        (out / f"{name}.xml").write_text(text, encoding="utf-8")

    def feed(name, fid, title, kind="rss"):
        return (f'<outline title={quoteattr(title)} text={quoteattr(title)} type="{kind}" id="{fid}" '
                f'xmlUrl="{base}/{name}.xml" htmlUrl="https://{name}.example/" updateInterval="-1"/>')

    (out / "feedlist.opml").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<opml version="1.0"><head><title>Liferea Feed List Export</title></head><body>
<outline title="Tech" text="Tech" type="folder" id="ftechaa" expanded="true">
{feed("alpha", "alphaaa", "Alpha Blog")}
<outline title="Nested" text="Nested" type="folder" id="fnested">{feed("gamma", "gammaaa", "Gamma Podcast")}</outline>
</outline>
<outline title="News" text="News" type="folder" id="fnewsaa">
{feed("beta", "betaaaa", "Beta & Sons News")}
{feed("video", "videoaa", "Video Channel", "atom")}
</outline>
{feed("hostile", "hostile", "Hostile Feed")}
<outline title="Unread" text="Unread" type="vfolder" id="vunread" matchType="any" unreadOnly="false">
<outline type="rule" text="Read status" rule="unread" value="" additive="true"/></outline>
<outline title="Important" text="Important" type="vfolder" id="vimport" matchType="any" unreadOnly="false">
<outline type="rule" text="Flag status" rule="flagged" value="" additive="true"/></outline>
</body></opml>
""", encoding="utf-8")


if __name__ == "__main__":
    main()
