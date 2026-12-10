"""Read playlists and tracks from SoundCloud's public web pages.

Everything here is what a visitor's browser gets: no API keys, no login. Each
page embeds its own data in `window.__sc_hydration`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Page, sync_playwright

TRACK_LINKS = ".trackList a.trackItem__trackTitle"

# A first visit gets a cookie banner and, some seconds later, a sign-in popup.
# Both lock scrolling. Their timing varies, so rather than race to click them
# away, hide them and force scrolling on. No cookies get accepted this way.
UNLOCK_SCROLLING = """
.auth-modal, .webAuthContainerWrapper, #onetrust-consent-sdk { display: none !important }
html, body { overflow: auto !important }
"""


class SoundCloudError(Exception):
    pass


@dataclass
class Track:
    url: str
    title: str
    artist: str
    uploader: str
    duration: float  # seconds
    downloadable: bool = False
    purchase_url: str = ""
    purchase_title: str = ""
    description: str = ""


def clean_url(url: str) -> str:
    """Drop the query string (`?in=...`, `?si=...`). The path keeps the
    `s-xxxx` secret of a private share link."""

    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.").removeprefix("m.")
    return urlunsplit(("https", host, parts.path.rstrip("/"), "", ""))


@contextmanager
def open_browser(show: bool = False) -> Iterator[Page]:
    """A page in the installed Edge or Chrome."""

    with sync_playwright() as playwright:
        problems = []
        for channel in ("msedge", "chrome"):
            try:
                browser = playwright.chromium.launch(channel=channel, headless=not show)
                break
            except BrowserError as exc:
                problems.append(str(exc).splitlines()[0])
        else:
            raise SoundCloudError(f"Could not start Edge or Chrome: {'; '.join(problems)}")
        try:
            page = browser.new_page()
            page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font")
                else route.continue_(),
            )
            yield page
        finally:
            browser.close()


def _hydration(page: Page, url: str) -> dict:
    """Open `url` and return its embedded data, keyed by kind."""

    try:
        response = page.goto(url, wait_until="domcontentloaded")
        if response and response.status >= 400:
            raise SoundCloudError(f"HTTP {response.status} for {url}")
        page.wait_for_function("window.__sc_hydration", timeout=15_000)
        entries = page.evaluate("window.__sc_hydration")
    except BrowserError as exc:
        raise SoundCloudError(
            f"Could not read {url}: {str(exc).splitlines()[0]} "
            "(if SoundCloud is asking for a captcha, retry with --show-browser)"
        ) from exc
    return {entry["hydratable"]: entry["data"] for entry in entries}


def _to_track(url: str, data: dict) -> Track:
    uploader = (data.get("user") or {}).get("username") or ""
    metadata = data.get("publisher_metadata") or {}
    return Track(
        url=url,
        title=(data.get("title") or "").strip(),
        artist=(metadata.get("artist") or uploader).strip(),
        uploader=uploader,
        duration=(data.get("full_duration") or data.get("duration") or 0) / 1000,
        downloadable=bool(data.get("downloadable") and data.get("has_downloads_left")),
        purchase_url=data.get("purchase_url") or "",
        purchase_title=data.get("purchase_title") or "",
        description=data.get("description") or "",
    )


def _playlist_links(page: Page, expected: int) -> list[str]:
    """The playlist page renders tracks as you scroll; keep going until all are
    there or nothing new shows up for a while."""

    page.add_style_tag(content=UNLOCK_SCROLLING)
    count, idle = 0, 0
    while count < expected and idle < 10:
        # Up first: at the bottom already, scrolling down fires no scroll event,
        # and the next batch only loads on one.
        page.mouse.wheel(0, -2_000)
        page.wait_for_timeout(200)
        page.mouse.wheel(0, 20_000)
        page.wait_for_timeout(500)
        now = page.locator(TRACK_LINKS).count()
        idle = idle + 1 if now == count else 0
        count = now
    return page.eval_on_selector_all(TRACK_LINKS, "links => links.map(a => a.href)")


def read_playlist(page: Page, url: str) -> tuple[str, list[str], int]:
    """Return `(name, track urls, track count SoundCloud claims)`. A single
    track URL comes back as a one-track playlist."""

    url = clean_url(url)
    if urlsplit(url).netloc not in ("soundcloud.com", "on.soundcloud.com"):
        raise SoundCloudError("That is not a SoundCloud URL.")
    data = _hydration(page, url)
    if "playlist" in data:
        playlist = data["playlist"]
        expected = playlist.get("track_count") or len(playlist.get("tracks") or [])
        links = [clean_url(link) for link in _playlist_links(page, expected)]
        return playlist.get("title") or "playlist", links, expected
    if "sound" in data:
        return "singles", [clean_url(page.url)], 1
    raise SoundCloudError("No playlist or track on that page (private? use its share link).")


def read_track(page: Page, url: str) -> Track:
    data = _hydration(page, url)
    if "sound" not in data:
        raise SoundCloudError(f"No track data on {url}")
    return _to_track(url, data["sound"])
