"""Command line: preview by default, write with --apply."""

import argparse
import logging
import sys
from pathlib import Path

from mutagen import File as AudioFile
from mutagen import MutagenError
from rbtagger import library as rb
from scdownloader.library import Library

from rbcopy import rekordbox
from rbcopy.match import Change, Match, Track, match, plan

REPORT = rekordbox.BACKUPS.parent / "report.md"


def file_tracks(folders: list[Path]) -> list[Track]:
    """Audio files not yet in rekordbox, for a preview. The folder name stands
    in for the playlist."""

    tracks = []
    for path in sorted(Library(folders).files):
        try:
            audio = AudioFile(path, easy=True)
        except (MutagenError, OSError):
            audio = None
        tags = getattr(audio, "tags", None)

        def tag(name: str, tags=tags) -> str:
            try:
                return str(tags[name][0])
            except (KeyError, IndexError, TypeError, ValueError):
                return ""

        tracks.append(
            Track(
                id="",
                title=tag("title") or path.stem,
                artist=tag("artist"),
                length=round(getattr(getattr(audio, "info", None), "length", 0)),
                path=str(path),
                playlists={path.parent.name.casefold()},
            )
        )
    return tracks


def _gets(change: Change, names: dict[str, str]) -> str:
    parts = []
    if change.rating:
        parts.append(f"{change.rating} star(s)")
    if change.tags:
        parts.append("tags " + ", ".join(names[t] for t in change.tags))
    if change.cues:
        parts.append(f"{len(change.cues)} cue(s)")
    parts += [n for n, value in (("colour", change.color), ("genre", change.genre),
                                 ("comment", change.comment)) if value]
    return "; ".join(parts)


def _label(track: Track) -> str:
    return f"{track.artist} - {track.title}" if track.artist else track.title


def report_text(results: list[Match], changes: list[Change], names: dict[str, str]) -> str:
    """Everything worth checking before --apply."""

    copying, nothing, unsure, unmatched = [], [], [], []
    for result, change in zip(results, changes, strict=True):
        head = f"- {_label(result.target)}"
        if result.sources:
            lines = [head, f"  - from: {_label(result.sources[0])}"]
            if change:
                lines.append(f"  - gets: {_gets(change, names)}")
            if change.cue_note:
                lines.append(f"  - {change.cue_note}")
            (copying if change else nothing).append("\n".join(lines))
        elif result.unsure:
            similar = [f"  - similar: {_label(s)}" for s in result.unsure]
            unsure.append("\n".join([head, *similar]))
        else:
            unmatched.append(head)

    text = ["# rbcopy preview"]
    for title, group in (
        ("Will get metadata (check the 'from' lines)", copying),
        ("Not sure which streamed track: nothing is copied", unsure),
        ("Matched, but nothing new to copy", nothing),
        ("No streamed track found", unmatched),
    ):
        if group:
            text += ["", f"## {title} ({len(group)})", "", *group]
    return "\n".join(text) + "\n"


def main() -> None:
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
    parser = argparse.ArgumentParser(
        prog="rbcopy",
        description="Copy stars, My Tags, comments and cues from streamed tracks in your "
        "rekordbox library to their MP3s. Previews unless --apply is given.",
    )
    parser.add_argument("--apply", action="store_true", help="write to rekordbox (close it first)")
    parser.add_argument(
        "--folder", default="mp3", help="rekordbox playlist folder holding the MP3s (default: mp3)"
    )
    parser.add_argument(
        "--files",
        type=Path,
        action="append",
        help="preview against audio files on disk that are not imported yet (repeatable)",
    )
    parser.add_argument("--no-cues", action="store_true", help="don't copy cue points")
    parser.add_argument("--library", type=Path, default=rb.DEFAULT_LIBRARY, help="master.db")
    args = parser.parse_args()
    if args.apply and args.files:
        parser.error("--files is a preview: import the files into rekordbox before --apply")
    if not args.library.is_file():
        parser.error(f"no rekordbox library at {args.library}")
    logging.getLogger("pyrekordbox").setLevel(logging.ERROR)

    collection = rekordbox.read(args.library, args.folder)
    if args.files:
        targets = file_tracks(args.files)
    else:
        if not collection.folder_found:
            raise SystemExit(
                f"No playlist folder '{args.folder}' in rekordbox yet. Import your MP3s into "
                f"playlists inside it, or preview now with --files <folder with MP3s>."
            )
        targets = collection.targets
    if not targets:
        raise SystemExit("No tracks to match.")

    print(f"Matching {len(targets)} MP3(s) against {len(collection.streamed)} streamed tracks...")
    results = match(targets, collection.streamed)
    changes = [plan(result, not args.no_cues) for result in results]
    todo = [change for change in changes if change]

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(report_text(results, changes, collection.tag_names), encoding="utf-8")
    print(f"  Matched:            {sum(bool(r.sources) for r in results)}")
    print(f"  Not sure:           {sum(bool(r.unsure) for r in results)}")
    print(f"  No streamed track:  {sum(not r.sources and not r.unsure for r in results)}")
    print(f"  Would get metadata: {len(todo)}")
    print(f"    stars {sum(bool(c.rating) for c in todo)}, "
          f"My Tags {sum(bool(c.tags) for c in todo)}, "
          f"cues {sum(bool(c.cues) for c in todo)}, "
          f"comments {sum(bool(c.comment) for c in todo)}")
    print(f"  Report: {REPORT}")

    if not args.apply:
        if not args.files:
            print("Nothing written. Read the report, close rekordbox, then run with --apply.")
        return
    if not todo:
        print("Nothing to write.")
        return
    try:
        backup = rekordbox.write(args.library, todo, collection.tag_names)
    except rb.WriteError as error:
        raise SystemExit(f"Not saved: {error}") from error
    print(f"Saved {len(todo)} track(s). Backup from before: {backup}")
