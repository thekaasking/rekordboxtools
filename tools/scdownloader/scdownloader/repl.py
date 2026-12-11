"""Tie it together: paste a playlist URL, get a link list and MP3s."""

import re
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

from scdownloader import mp3, report
from scdownloader.freedl import LinkResolver, Verdict, classify
from scdownloader.library import Library
from scdownloader.soundcloud import (
    SoundCloudError,
    Track,
    open_browser,
    read_playlist,
    read_track,
)
from scdownloader.store import Cache, Decisions

EXIT_COMMANDS = {"quit", "exit", "q"}
MARK_COMMANDS = {"have", "missing", "skip", "forget"}
MAX_TABS = 25

HELP = """\
  <playlist url>   scan it
  open             show the last link list
  open 10          open the next 10 free downloads in your browser
  have 3 7-9       you have these (numbers as in the link list)
  missing 3        that match is wrong, you don't have it
  skip 3           not interested
  forget 3         undo have / missing / skip
  rescan           scan the last playlist again (after downloading)
  refresh          same, but reload every track page
  help, quit"""


@dataclass
class Options:
    output_dir: Path
    libraries: list[Path]
    dry_run: bool = False
    show_browser: bool = False
    refresh: bool = False
    state_dir: Path = field(default_factory=lambda: Path.home() / ".scdownloader")


@dataclass
class Session:
    """The last scan, which the REPL commands act on."""

    url: str
    name: str
    target_dir: Path
    items: list[report.Item]
    library: Library
    decisions: Decisions
    opened: set[str] = field(default_factory=set)

    def write(self) -> Path:
        return report.write(self.target_dir, self.name, self.items)


def folder_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "playlist"


def make_item(
    number: int, track: Track, verdict: Verdict, library: Library, decisions: Decisions
) -> report.Item:
    """Match a track against your files, then apply what you said about it."""

    local, path = library.find(
        track.title, track.artist, track.duration, decisions.rejected(track.url)
    )
    mark = decisions.mark(track.url)
    length = library.length(path) if path else None
    if mark == "have":
        local, length = "yes", None  # your call: no length warning
    return report.Item(track, verdict, local, path, length, number=number, skip=mark == "skip")


def scan(url: str, options: Options) -> tuple[Session, list[str]]:
    """Read the playlist and judge every track."""

    library = Library(options.libraries)
    print(f"Indexed {len(library.files)} local audio file(s).")
    decisions = Decisions(options.state_dir)
    cache = Cache(options.state_dir, options.refresh)

    items: list[report.Item] = []
    problems: list[str] = []
    cached = 0
    resolver = LinkResolver(cache.links)
    try:
        with open_browser(options.show_browser) as page:
            # The playlist itself is always read live, so new tracks show up.
            name, links, expected = read_playlist(page, url)
            print(f"'{name}': {len(links)} track(s).")
            if len(links) < expected:
                problems.append(
                    f"SoundCloud says {expected} tracks but showed {len(links)}. "
                    "The rest are removed or region-blocked, or the page did not finish "
                    "loading: run again, or try --show-browser."
                )
            for number, link in enumerate(links, start=1):
                track = cache.track(link)
                if track:
                    cached += 1
                else:
                    try:
                        track = read_track(page, link)
                    except SoundCloudError as exc:
                        problems.append(str(exc))
                        print(f"[{number}/{len(links)}] FAILED {link}")
                        continue
                    cache.add_track(track)
                verdict = classify(track, resolver)
                item = make_item(number, track, verdict, library, decisions)
                items.append(item)
                have = {"yes": "have", "maybe": "similar", "no": "missing"}[item.local]
                if item.skip:
                    have = "skip"
                file = f"  -> {report.where(item.path)}" if item.path else ""
                print(f"[{number}/{len(links)}] {have:7} {verdict.status:5} {track.title}{file}")
    finally:
        resolver.close()
        cache.save()  # also when interrupted: the next run picks up from here
    if cached:
        print(f"{cached} track page(s) from cache ('refresh' or --refresh reloads them).")
    target_dir = options.output_dir / folder_name(name)
    return Session(url, name, target_dir, items, library, decisions), problems


def fetch_mp3s(session: Session) -> None:
    todo = [
        i for i in session.items
        if i.local == "no" and not i.skip and i.verdict.status == "none"
    ]
    if not todo:
        return
    print(f"\nDownloading MP3s for {len(todo)} track(s) without a free download...")
    session.target_dir.mkdir(parents=True, exist_ok=True)
    for number, item in enumerate(todo, start=1):
        # yt-dlp would hand back the very file you rejected
        existing = session.target_dir / f"{mp3.file_name(item.track)}.mp3"
        try:
            if existing in session.decisions.rejected(item.track.url):
                raise mp3.NoMatch(f"you rejected {existing.name}; delete it to retry")
            item.path = mp3.download(item.track, session.target_dir)
            status = "OK"
        except Exception as exc:  # noqa: BLE001  (one bad track must not end the run)
            item.mp3 = f"MP3 failed: {' '.join(str(exc).split())[:200]}"
            status = "FAIL"
        print(f"[{number}/{len(todo)}] {status} {item.track.title}")
        if item.mp3:
            print(f"      {item.mp3}")


def process_playlist(url: str, options: Options) -> Session | None:
    start = time.monotonic()
    try:
        session, problems = scan(url, options)
    except SoundCloudError as exc:
        print(exc)
        return None

    page = session.write()  # a long scan is never lost
    try:
        if not options.dry_run:
            fetch_mp3s(session)
    finally:
        session.write()
        items = session.items

        print("\nSummary:")
        owned = report.owned(items)
        differ = sum(report.length_differs(i) for i in owned)
        note = f" ({differ} with a different length, worth a look)" if differ else ""
        print(f"  Already have: {len(owned)}{note}")
        for folder, count in report.folders(items):
            print(f"      {count:4}  {folder}")
        for heading, group in report.sections(items):
            if group:
                print(f"  {heading}: {len(group)}")
        if skipped := sum(i.skip for i in items):
            print(f"  Skipped by you: {skipped}")
        print(f"  MP3s downloaded: {sum(i.local == 'no' and bool(i.path) for i in items)}")
        for problem in problems:
            print(f"  Warning: {problem}")
        print(f"  Time elapsed: {time.monotonic() - start:.0f}s")
        print(f"  Link list: {page}")
        print(f"  Log: {report.write_log(session.target_dir, url, items)}\n")
    return session


def parse_numbers(words: list[str]) -> list[int]:
    """`["3", "7-9", "12,14"]` -> `[3, 7, 8, 9, 12, 14]`. Raises ValueError."""

    numbers: list[int] = []
    for part in ",".join(words).split(","):
        if not part:
            continue
        first, dash, last = part.lstrip("#").partition("-")
        start = int(first)
        end = int(last) if dash else start
        if end < start or end - start > 10_000:
            raise ValueError(part)
        numbers += range(start, end + 1)
    return numbers


def apply_mark(session: Session, command: str, numbers: list[int]) -> None:
    by_number = {item.number: index for index, item in enumerate(session.items)}
    for number in numbers:
        if number not in by_number:
            print(f"No track #{number}.")
            continue
        item = session.items[by_number[number]]
        url = item.track.url
        if command == "missing":
            session.decisions.reject(url, item.path)
        elif command == "forget":
            session.decisions.forget(url)
        else:
            session.decisions.set_mark(url, command)
        updated = make_item(number, item.track, item.verdict, session.library, session.decisions)
        session.items[by_number[number]] = updated
        state = "skipped" if updated.skip else {
            "yes": "have", "maybe": "similar file", "no": "missing"
        }[updated.local]
        print(f"#{number} {item.track.title}: {state}")
    session.write()


def open_next(session: Session, count: int) -> None:
    """Open the next free downloads that haven't been opened this session."""

    waiting = [
        i for i in session.items
        if i.local != "yes" and not i.skip and report.download_link(i)
    ]
    if not waiting:
        print("No free downloads left to open.")
        return
    todo = [i for i in waiting if i.track.url not in session.opened]
    if not todo:
        session.opened.clear()
        todo = waiting
        print("All were opened once; starting over.")
    batch = todo[: min(count, MAX_TABS)]
    for item in batch:
        webbrowser.open(report.download_link(item))
        session.opened.add(item.track.url)
        print(f"#{item.number} {item.track.title}")
    print(f"Opened {len(batch)}, {len(todo) - len(batch)} to go.")


def handle(command: str, session: Session | None, options: Options) -> Session | None:
    """Run one REPL command; returns the (possibly new) session."""

    name, *arguments = command.split()
    name = name.lower()
    if name == "help":
        print(HELP)
    elif "soundcloud.com" in name:
        return process_playlist(command, options) or session
    elif name not in MARK_COMMANDS | {"open", "rescan", "refresh"}:
        print("Unknown command; 'help' lists them.")
    elif session is None:
        print("Scan a playlist first.")
    elif name in ("rescan", "refresh"):
        again = Options(**{**vars(options), "refresh": name == "refresh"})
        new = process_playlist(session.url, again)
        if new:
            new.opened = session.opened
            return new
    elif name == "open" and not arguments:
        webbrowser.open((session.target_dir / report.PAGE).resolve().as_uri())
    else:
        try:
            numbers = parse_numbers(arguments)
        except ValueError:
            numbers = []
        if not numbers:
            print(f"Give a number, for example: {name} {10 if name == 'open' else 3}")
        elif name == "open":
            open_next(session, numbers[0])
        else:
            apply_mark(session, name, numbers)
    return session


def run(url: str | None, options: Options) -> None:
    try:
        if url:
            if process_playlist(url, options) is None:
                raise SystemExit(1)
            return

        print("scdownloader: paste a SoundCloud playlist URL.")
        print(f"Output: {options.output_dir}")
        print(f"Searching: {', '.join(map(str, options.libraries))}")
        print("'help' lists the commands, 'quit' exits.\n")
        session = None
        while True:
            try:
                command = input("scdownloader> ").strip()
            except EOFError:
                break
            if command.lower() in EXIT_COMMANDS:
                break
            if command:
                session = handle(command, session, options)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        raise SystemExit(130) from None
