"""Tie it together: paste a playlist URL, get a link list and MP3s."""

import re
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from scdownloader import mp3, report
from scdownloader.freedl import LinkResolver, classify
from scdownloader.library import Library
from scdownloader.soundcloud import (
    SoundCloudError,
    open_browser,
    read_playlist,
    read_track,
)

EXIT_COMMANDS = {"quit", "exit", "q"}


@dataclass
class Options:
    output_dir: Path
    libraries: list[Path]
    dry_run: bool = False
    show_browser: bool = False


def folder_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "playlist"


def scan(url: str, options: Options) -> tuple[str, list[report.Item], list[str]]:
    """Read the playlist and judge every track."""

    library = Library(options.libraries)
    print(f"Indexed {len(library.files)} local audio file(s).")

    items: list[report.Item] = []
    problems: list[str] = []
    resolver = LinkResolver()
    try:
        with open_browser(options.show_browser) as page:
            name, links, expected = read_playlist(page, url)
            print(f"'{name}': {len(links)} track(s).")
            if len(links) < expected:
                problems.append(
                    f"SoundCloud says {expected} tracks but showed {len(links)} "
                    "The rest are removed or region-blocked, or the page did not finish "
                    "loading: run again, or try --show-browser."
                )
            for number, link in enumerate(links, start=1):
                try:
                    track = read_track(page, link)
                except SoundCloudError as exc:
                    problems.append(str(exc))
                    print(f"[{number}/{len(links)}] FAILED {link}")
                    continue
                verdict = classify(track, resolver)
                local, path = library.find(track.title, track.artist, track.duration)
                length = library.length(path) if path else None
                items.append(report.Item(track, verdict, local, path, length))
                have = {"yes": "have", "maybe": "similar", "no": "missing"}[local]
                print(f"[{number}/{len(links)}] {have:7} {verdict.status:5} {track.title}")
    finally:
        resolver.close()
    return name, items, problems


def fetch_mp3s(items: list[report.Item], target_dir: Path) -> None:
    todo = [i for i in items if i.local == "no" and i.verdict.status == "none"]
    if not todo:
        return
    print(f"\nDownloading MP3s for {len(todo)} track(s) without a free download...")
    target_dir.mkdir(parents=True, exist_ok=True)
    for number, item in enumerate(todo, start=1):
        try:
            item.path = mp3.download(item.track, target_dir)
            status = "OK"
        except Exception as exc:  # noqa: BLE001  (one bad track must not end the run)
            item.mp3 = f"MP3 failed: {' '.join(str(exc).split())[:200]}"
            status = "FAIL"
        print(f"[{number}/{len(todo)}] {status} {item.track.title}")
        if item.mp3:
            print(f"      {item.mp3}")


def process_playlist(url: str, options: Options) -> Path | None:
    start = time.monotonic()
    try:
        name, items, problems = scan(url, options)
    except SoundCloudError as exc:
        print(exc)
        return None

    target_dir = options.output_dir / folder_name(name)
    page = report.write(target_dir, name, items)  # a long scan is never lost
    try:
        if not options.dry_run:
            fetch_mp3s(items, target_dir)
    finally:
        report.write(target_dir, name, items)

        print("\nSummary:")
        owned = report.owned(items)
        differ = sum(report.length_differs(i) for i in owned)
        note = f" ({differ} with a different length, worth a look)" if differ else ""
        print(f"  Already have: {len(owned)}{note}")
        for heading, group in report.sections(items):
            if group:
                print(f"  {heading}: {len(group)}")
        print(f"  MP3s downloaded: {sum(i.local == 'no' and bool(i.path) for i in items)}")
        for problem in problems:
            print(f"  Warning: {problem}")
        print(f"  Time elapsed: {time.monotonic() - start:.0f}s")
        print(f"  Link list: {page}\n")
    return page


def run(url: str | None, options: Options) -> None:
    try:
        if url:
            if process_playlist(url, options) is None:
                raise SystemExit(1)
            return

        print("scdownloader: paste a SoundCloud playlist URL.")
        print(f"Output: {options.output_dir}")
        print(f"Searching: {', '.join(map(str, options.libraries))}")
        print("'open' shows the last link list, 'quit' exits.\n")
        last = None
        while True:
            try:
                command = input("playlist url> ").strip()
            except EOFError:
                break
            if command.lower() in EXIT_COMMANDS:
                break
            if command.lower() == "open":
                if last:
                    webbrowser.open(last.resolve().as_uri())
                else:
                    print("Nothing scanned yet.")
            elif command:
                last = process_playlist(command, options) or last
    except KeyboardInterrupt:
        print("\nInterrupted.")
        raise SystemExit(130) from None
