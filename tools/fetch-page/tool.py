"""Fetch a public web page and return its readable text."""

import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin

from keel.toolkit import fail, run

SKIP = {"script", "style", "noscript", "svg", "template", "head"}
BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "header", "footer"}


class Reader(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.parts, self.links, self.title = base, [], [], ""
        self.skip, self.in_title = 0, False

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        if tag == "title":
            self.in_title = True
        if tag in BLOCK:
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            if href and not href.startswith(("#", "javascript:", "mailto:")):
                self.links.append(urljoin(self.base, href))

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def main(url: str, max_chars: int = 12000, include_links: bool = False):
    if not url.startswith(("https://", "http://")):
        fail("url must start with https://")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Keel fetch-page)"})
    try:
        with urllib.request.urlopen(request, timeout=25) as resp:
            raw = resp.read(3_000_000)
            ctype = resp.headers.get("Content-Type", "")
            final_url = resp.geturl()
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        fail(f"{url} answered {exc.code} {exc.reason}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        fail(f"could not reach {url}: {getattr(exc, 'reason', exc)}")
    html = raw.decode(charset, errors="replace")
    if "html" not in ctype:
        return {"final_url": final_url, "title": "", "text": html[:max_chars], "truncated": len(html) > max_chars}
    reader = Reader(final_url)
    reader.feed(html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(reader.parts))
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    out = {"final_url": final_url, "title": reader.title.strip(), "text": text[:max_chars],
           "truncated": len(text) > max_chars}
    if include_links:
        out["links"] = list(dict.fromkeys(reader.links))[:50]
    return out


run(main)
