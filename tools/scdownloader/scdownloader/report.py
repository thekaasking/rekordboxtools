"""Write what was found into the playlist folder."""

import html
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from scdownloader.freedl import Link, Verdict
from scdownloader.library import same_length
from scdownloader.soundcloud import Track


@dataclass
class Item:
    track: Track
    verdict: Verdict
    local: str  # "yes", "maybe" or "no"
    path: Path | None = None  # the matching or downloaded file
    length: float | None = None  # of the matching file, in seconds
    mp3: str = ""  # why the MP3 download failed
    number: int = 0  # position in the playlist, used by the REPL commands
    skip: bool = False


PAGE = "free-downloads.html"
SKIPPED = "Skipped by you"


LABELS = {
    "soundcloud": "SoundCloud download button",
    "gate": "download gate",
    "file": "file host",
    "bandcamp": "Bandcamp",
    "link": "link",
}


def sections(items: list[Item]) -> list[tuple[str, list[Item]]]:
    """The lists worth acting on. Tracks you have are in `owned`."""

    wanted = [i for i in items if i.local != "yes" and not i.skip]
    return [
        ("Free downloads to grab", [i for i in wanted if i.verdict.status == "free"]),
        ("Check by hand (maybe free)", [i for i in wanted if i.verdict.status == "check"]),
        (
            "No free download, no MP3 yet",
            [i for i in wanted if i.verdict.status == "none" and not i.path],
        ),
        (
            "No free download, but a local file looks similar",
            [i for i in wanted if i.verdict.status == "none" and i.local == "maybe"],
        ),
    ]


OWNED = "Counted as already yours (check the matches)"


def length_differs(item: Item) -> bool:
    return item.length is not None and not same_length(item.length, item.track.duration)


def owned(items: list[Item]) -> list[Item]:
    """Tracks matched to a file, the doubtful ones (other length) first."""

    have = (i for i in items if i.local == "yes" and not i.skip)
    return sorted(have, key=lambda i: not length_differs(i))


def download_link(item: Item) -> str:
    """Where to go for a free download, or "" if there is none."""

    if item.verdict.status != "free":
        return ""
    alive = [
        link for link in item.verdict.links
        if not link.dead and link.url.lower().startswith(("http://", "https://"))
    ]
    # a gate, file or download button beats a link merely labelled "free"
    alive.sort(key=lambda link: link.kind not in ("soundcloud", "gate", "file"))
    return alive[0].url if alive else ""


def where(path: Path) -> str:
    """The path as you'd say it: from the Music folder (`DJ\\...`, `Downloads\\...`)."""

    music = Path.home() / "Music"
    return str(path.relative_to(music)) if path.is_relative_to(music) else str(path)


def folders(items: list[Item]) -> list[tuple[str, int]]:
    """How many of your tracks sit in which folder."""

    counts = Counter(
        where(i.path.parent) if i.path else "marked by you, no file" for i in owned(items)
    )
    return sorted(counts.items(), key=lambda pair: pair[0].casefold())


def write_log(target_dir: Path, url: str, items: list[Item]) -> Path:
    """Append this run to the playlist's log: every track and where its file is."""

    log = target_dir / "scdownloader.log"
    lines = [f"=== {datetime.now():%Y-%m-%d %H:%M} {url}"]
    for item in items:
        if item.skip:
            state = "skipped"
        elif item.local == "yes":
            state = "have"
        elif item.local == "maybe":
            state = "similar"
        else:
            state = "downloaded" if item.path else "missing"
        file = f" -> {where(item.path)}" if item.path else ""
        lines.append(f"#{item.number:<4} {state:10} {item.track.title}{file}")
    lines += [f"have in {folder}: {count}" for folder, count in folders(items)]
    with log.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n\n")
    return log


def _time(seconds: float) -> str:
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes}:{seconds:02}"


def _lengths(item: Item) -> str:
    if item.length is None:
        return ""
    text = f"file {_time(item.length)}, track {_time(item.track.duration)}"
    return f"LENGTHS DIFFER: {text}" if length_differs(item) else text


def _note(item: Item) -> str:
    notes = []
    if item.local == "maybe" and item.path:
        lengths = _lengths(item)
        notes.append(f"similar file: {where(item.path)}" + (f" ({lengths})" if lengths else ""))
    if item.mp3:
        notes.append(item.mp3)
    return "; ".join(notes)


def _label(link: Link) -> str:
    return LABELS[link.kind] + (" (looks dead)" if link.dead else "")


def _markdown(name: str, items: list[Item]) -> str:
    lines = [f"# {name}"]
    for heading, group in sections(items):
        if not group:
            continue
        lines += ["", f"## {heading} ({len(group)})", ""]
        for item in group:
            lines.append(f"- [ ] #{item.number} {item.track.artist} - {item.track.title}")
            lines.append(f"  - track: {item.track.url}")
            lines += [f"  - {_label(link)}: {link.url}" for link in item.verdict.links]
            if _note(item):
                lines.append(f"  - {_note(item)}")
    if have := owned(items):
        lines += ["", f"## {OWNED} ({len(have)})", ""]
        for item in have:
            lines.append(f"- #{item.number} {item.track.artist} - {item.track.title}")
            lines.append(f"  - file: {item.path or 'marked by you'}")
            if _lengths(item):
                lines.append(f"  - {_lengths(item)}")
    if skipped := [i for i in items if i.skip]:
        lines += ["", f"## {SKIPPED} ({len(skipped)})", ""]
        lines += [f"- #{i.number} {i.track.artist} - {i.track.title}" for i in skipped]
    return "\n".join(lines) + "\n"


def _anchor(url: str, text: str) -> str:
    # Links come from other people's descriptions: web URLs only.
    href = url if url.lower().startswith(("http://", "https://")) else "#"
    return (
        f'<a href="{html.escape(href)}" target="_blank" rel="noreferrer">'
        f"{html.escape(text)}</a>"
    )


def _html(name: str, items: list[Item]) -> str:
    body = [f"<h1>{html.escape(name)}</h1>"]
    for heading, group in sections(items):
        if not group:
            continue
        body.append(f"<h2>{html.escape(heading)} ({len(group)})</h2><ol>")
        for item in group:
            title = f"{item.track.artist} - {item.track.title}"
            links = " · ".join(_anchor(link.url, _label(link)) for link in item.verdict.links)
            body.append(
                f"<li value='{item.number}'>{_anchor(item.track.url, title)}<br>{links} "
                f"<small>{html.escape(_note(item))}</small></li>"
            )
        body.append("</ol>")
    if have := owned(items):
        body.append(f"<h2>{html.escape(OWNED)} ({len(have)})</h2><ol>")
        for item in have:
            title = f"{item.track.artist} - {item.track.title}"
            body.append(
                f"<li value='{item.number}'>{_anchor(item.track.url, title)}<br>"
                f"{html.escape(where(item.path) if item.path else 'marked by you')} "
                f"<small>{html.escape(_lengths(item))}</small></li>"
            )
        body.append("</ol>")
    if skipped := [i for i in items if i.skip]:
        body.append(f"<h2>{SKIPPED} ({len(skipped)})</h2><ol>")
        body += [
            f"<li value='{i.number}'>"
            f"{_anchor(i.track.url, f'{i.track.artist} - {i.track.title}')}</li>"
            for i in skipped
        ]
        body.append("</ol>")
    return (
        "<!doctype html><meta charset='utf-8'>"
        f"<title>{html.escape(name)}</title>"
        "<style>body{font:15px system-ui;max-width:60em;margin:2em auto;padding:0 1em}"
        "li{margin:.6em 0}a:visited{color:#999}small{color:#777}</style>" + "".join(body)
    )


def write(target_dir: Path, name: str, items: list[Item]) -> Path:
    """(Re)write the link lists and the playlist file; returns the HTML list."""

    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "free-downloads.md").write_text(_markdown(name, items), encoding="utf-8")
    page = target_dir / PAGE
    page.write_text(_html(name, items), encoding="utf-8")

    playlist = ["#EXTM3U"]
    for item in items:
        if item.local != "maybe" and item.path and not item.skip:
            playlist.append(f"#EXTINF:{round(item.track.duration)},{item.track.title}")
            playlist.append(str(item.path.resolve()))
    (target_dir / f"{target_dir.name}.m3u8").write_text(
        "\n".join(playlist) + "\n", encoding="utf-8"
    )
    return page
