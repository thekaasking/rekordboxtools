"""Decide whether a track has a free download, from its page data."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx

from scdownloader.soundcloud import Track

# Download gates: free, usually in exchange for a follow or an email address.
GATES = (
    "hypeddit.com", "hypd.it", "toneden.io", "pumpyoursound.com", "theartistunion.com",
    "click.dj", "followfordownload.com", "linksr.io", "link.songrocket.com",
    "droploud.com", "gaterush.me", "mypromosound.com", "trackswap.org",
)
FILE_HOSTS = (
    "drive.google.com", "dropbox.com", "mediafire.com", "mega.nz", "wetransfer.com",
    "we.tl", "1drv.ms", "onedrive.live.com", "pixeldrain.com", "krakenfiles.com",
    "sendspace.com", "workupload.com",
)
SHORTENERS = (
    "bit.ly", "tinyurl.com", "cutt.ly", "t.ly", "rb.gy", "shorturl.at", "ow.ly",
    "is.gd", "buff.ly", "goo.su",
)
# Never a free download.
IGNORED = (
    "spotify.com", "apple.com", "beatport.com", "traxsource.com", "junodownload.com",
    "amazon.com", "deezer.com", "tidal.com", "youtube.com", "youtu.be", "instagram.com",
    "facebook.com", "tiktok.com", "twitter.com", "x.com", "snapchat.com", "twitch.tv",
    "soundcloud.com", "discord.gg", "discord.com", "paypal.com", "paypal.me",
)

FREE_WORDS = re.compile(
    r"free[\s_\-]*(?:dl\b|d/l|d\.l|download)|download[\s_\-]*(?:for[\s_\-]*)?free"
    r"|gratis[\s_\-]*download|\bfree\s*(?:wav|mp3)\b",
    re.IGNORECASE,
)
URL = re.compile(
    r"(?:https?://|\b(?:www\.)?(?:hypeddit\.com|toneden\.io|bit\.ly)/)[^\s<>\"')\]]+",
    re.IGNORECASE,
)


@dataclass
class Link:
    url: str
    kind: str  # "soundcloud", "gate", "file", "bandcamp" or "link"
    dead: bool = False


@dataclass
class Verdict:
    status: str  # "free", "check" (look yourself) or "none"
    links: list[Link]


def _on(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:  # descriptions contain all sorts of broken links
        return ""


def normalize_url(url: str) -> str:
    url = url.strip().rstrip(".,;:!|")
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    # SoundCloud wraps outgoing links in gate.sc
    if _host(url) == "gate.sc":
        target = parse_qs(urlsplit(url).query).get("url")
        if target:
            return normalize_url(target[0])
    return url


def _description_links(description: str) -> list[tuple[str, bool]]:
    """`(url, free wording nearby)`; nearby is the same line or the one above."""

    found, previous = [], ""
    for line in description.splitlines():
        if not line.strip():
            continue
        urls = URL.findall(line)
        near_free = bool(FREE_WORDS.search(line) or (urls and FREE_WORDS.search(previous)))
        found += [(normalize_url(url), near_free) for url in urls]
        previous = line
    return found


class LinkResolver:
    """Follow shorteners to where they really go, and spot dead links."""

    def __init__(self, cache: dict[str, dict] | None = None) -> None:
        self._client = httpx.Client(
            follow_redirects=True, timeout=10, headers={"User-Agent": "Mozilla/5.0"}
        )
        self._cache = {} if cache is None else cache

    def __call__(self, url: str) -> tuple[str, bool]:
        """Return `(final url, dead)`. Only a clear 404/410 counts as dead."""

        if url not in self._cache:
            try:
                with self._client.stream("GET", url) as response:
                    final, dead = str(response.url), response.status_code in (404, 410)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                return url, False  # not cached: may just be a hiccup
            self._cache[url] = {"at": time.time(), "url": final, "dead": dead}
        return self._cache[url]["url"], self._cache[url]["dead"]

    def close(self) -> None:
        self._client.close()


def classify(
    track: Track, resolve: Callable[[str], tuple[str, bool]] = lambda url: (url, False)
) -> Verdict:
    says_free = bool(FREE_WORDS.search(f"{track.title}\n{track.purchase_title}"))
    candidates = []
    if track.purchase_url:
        candidates.append((normalize_url(track.purchase_url), says_free, True))
    candidates += [(url, near, False) for url, near in _description_links(track.description)]

    free: list[Link] = []
    unsure: list[Link] = []
    seen = set()
    if track.downloadable:
        free.append(Link(track.url, "soundcloud"))

    for url, near_free, is_buy_link in candidates:
        dead = False
        if _on(_host(url), SHORTENERS):
            url, dead = resolve(url)
        host = _host(url)
        if url in seen or not host or _on(host, IGNORED):
            continue
        # gate hosts also get linked for self-promotion
        if urlsplit(url).path.rstrip("/") in ("", "/charts"):
            continue
        seen.add(url)

        if _on(host, GATES):
            kind, bucket = "gate", free
        elif _on(host, FILE_HOSTS):
            kind, bucket = "file", free if near_free or is_buy_link else unsure
        elif _on(host, ("bandcamp.com",)):
            kind, bucket = "bandcamp", free if near_free else unsure
        elif near_free:
            kind, bucket = "link", free
        elif is_buy_link or says_free:
            kind, bucket = "link", unsure
        else:
            continue
        dead = dead or resolve(url)[1]
        bucket.append(Link(url, kind, dead))

    if any(not link.dead for link in free):
        return Verdict("free", free + unsure)
    # Dead links, "free download" with nowhere obvious to click and Bandcamp
    # (maybe name-your-price) need a human.
    if free or says_free or any(link.kind == "bandcamp" for link in unsure):
        return Verdict("check", free + unsure)
    return Verdict("none", unsure)
