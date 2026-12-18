"""Published docs sites (Mintlify, ReadMe, GitBook, Docusaurus…) read by URL, for docs that aren't in a repo Syncline can see.

Pages are found from the site's sitemap (or the links on its start page) and read as text. URLs come from users,
so every fetch is https only and refuses hosts that resolve to private, loopback or link-local addresses.
"""
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException

from . import netsafe

MAX_BYTES = 3_000_000
MAX_PAGES = 120
SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|svg|ico|webp|css|js|json|xml|pdf|zip|woff2?|mp4)$", re.I)


class PageList(list[str]):
    """Pages discovered from a site plus whether discovery hit one of its safety caps."""

    def __init__(self, values=(), *, truncated: bool = False):
        super().__init__(values)
        self.truncated = truncated


def _safe_host(host: str) -> None:
    try:
        netsafe.public_ips(host)
    except socket.gaierror:
        raise HTTPException(400, f"Couldn't find {host}. Check the docs site URL.")
    except netsafe.UnsafeAddress:
        raise HTTPException(400, "That URL points to a private address. Use your public docs site.")


def fetch(url: str) -> tuple[str, str] | None:
    """(final url, body) for a public https page, or None when it isn't there."""
    for _ in range(4):  # follow up to 3 redirects, checking each hop
        u = urlparse(url)
        try:
            port = u.port
        except ValueError as exc:
            raise HTTPException(400, "The docs site URL has an invalid port.") from exc
        if u.scheme != "https" or not u.hostname or port not in (None, 443):
            raise HTTPException(400, "The docs site URL should start with https://")
        _safe_host(u.hostname)
        try:
            with netsafe.client().stream("GET", url, timeout=15, follow_redirects=False, headers={"User-Agent": "SynclineDocsBot/1.0", "Accept": "text/html,application/xhtml+xml,application/xml"}) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code in (404, 410):
                    return None
                if r.status_code >= 400:
                    raise HTTPException(502, f"The docs site returned HTTP {r.status_code}; its graph snapshot was not refreshed.")
                body = bytearray()
                for chunk in r.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise HTTPException(413, "A docs page or sitemap exceeds the safe read limit.")
                return url, body.decode(r.encoding or "utf-8", errors="replace")
        except netsafe.UnsafeAddress as exc:
            raise HTTPException(400, "A docs-site redirect resolved to a private address.") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(502, "The docs site could not be read; its graph snapshot was not refreshed.") from exc
    raise HTTPException(502, "The docs URL redirected too many times to read safely.")


def normalize(base: str) -> str:
    base = base.strip()
    parsed = urlparse(base)
    try:
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(400, "The docs site URL has an invalid port.") from exc
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or port not in (None, 443)):
        raise HTTPException(400, "The docs site URL should start with https://")
    return base.rstrip("/")


def _in_scope(url: str, base: str) -> bool:
    u, b = urlparse(url), urlparse(base)
    return u.hostname == b.hostname and (u.path.rstrip("/") + "/").startswith(b.path.rstrip("/") + "/") and not SKIP_EXT.search(u.path)


def _clean(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.hostname}{u.path.rstrip('/') or '/'}"


def list_pages(base: str) -> PageList:
    """Page URLs on the site under `base`, from its sitemap when it has one, otherwise from the links on its start page."""
    base = normalize(base)
    root = f"{urlparse(base).scheme}://{urlparse(base).hostname}"
    found: list[str] = []
    truncated = False
    for sitemap in (f"{base}/sitemap.xml", f"{root}/sitemap.xml"):
        got = fetch(sitemap)
        if not got:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", got[1])
        nested = [u for u in locs if u.endswith(".xml")]
        truncated = truncated or len(nested) > 5
        for sub in nested[:5]:
            more = fetch(sub)
            if more:
                locs += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", more[1])
        found = [_clean(u) for u in locs if not u.endswith(".xml") and _in_scope(u, base)]
        if found:
            break
    if not found:
        got = fetch(base)
        if got:
            found = [_clean(urljoin(got[0], h)) for h in re.findall(r'href="([^"#?]+)', got[1])]
            found = [u for u in found if _in_scope(u, base)] + [_clean(got[0])]
    seen, out = set(), []
    for u in found:
        if u not in seen:
            seen.add(u)
            out.append(u)
    out = sorted(out, key=lambda u: (u.count("/"), u))
    truncated = truncated or len(out) > MAX_PAGES
    return PageList(out[:MAX_PAGES], truncated=truncated)


class _Text(HTMLParser):
    """Readable text of a docs page: headings, paragraphs, lists, tables and code blocks; no nav, scripts or footers."""
    SKIP = {"script", "style", "nav", "footer", "header", "aside", "svg", "noscript", "form", "button"}
    BLOCK = {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table", "ul", "ol", "dt", "dd"}

    def __init__(self):
        super().__init__()
        self.out: list[str] = []
        self.skip = 0
        self.pre = 0
        self.main_seen = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag == "pre":
            self.pre += 1
            self.out.append("\n```\n")
        elif tag in ("h1", "h2", "h3", "h4"):
            self.out.append("\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "pre" and self.pre:
            self.pre -= 1
            self.out.append("\n```\n")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(data if self.pre else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        t = "".join(self.out)
        t = re.sub(r"[ \t]+\n", "\n", t)
        return re.sub(r"\n{3,}", "\n\n", t).strip()


def page_text(url: str) -> str | None:
    got = fetch(url)
    if not got:
        return None
    html = got[1]
    m = re.search(r"<main[\s>].*?</main>", html, re.S | re.I) or re.search(r"<article[\s>].*?</article>", html, re.S | re.I)
    p = _Text()
    p.feed(m.group(0) if m else html)
    return p.text() or None


def page_id(url: str, base: str) -> str:
    """What Syncline calls a page of a URL site: its path, e.g. /docs/config."""
    return urlparse(url).path.rstrip("/") or "/"


def page_url(site: dict, page: str) -> str:
    b = urlparse(site["baseUrl"])
    return f"{b.scheme}://{b.hostname}{page}"
