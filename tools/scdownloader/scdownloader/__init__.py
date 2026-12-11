"""Command line entry point."""

import argparse
import sys
from pathlib import Path

MUSIC = Path.home() / "Music"
DEFAULT_LIBRARIES = [MUSIC / "DJ", MUSIC / "Downloads"]
DEFAULT_OUTPUT = MUSIC / "Downloads"


def main() -> None:
    # Track titles are full of emoji; a cp1252 console would crash on them.
    sys.stdout.reconfigure(errors="replace", line_buffering=True)

    parser = argparse.ArgumentParser(
        prog="scdownloader",
        description="Find free downloads for a SoundCloud playlist and get MP3s "
        "for the tracks that have none.",
    )
    parser.add_argument("url", nargs="?", help="playlist (or track) URL; omit for the REPL")
    parser.add_argument("-o", "--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "-l",
        "--library",
        type=Path,
        action="append",
        help="folder to search for tracks you already have (repeatable)",
    )
    parser.add_argument("-n", "--dry-run", action="store_true", help="report only, no MP3s")
    parser.add_argument("--show-browser", action="store_true", help="show the browser window")
    parser.add_argument(
        "--refresh", action="store_true", help="reload track pages instead of using the cache"
    )
    args = parser.parse_args()

    from scdownloader.repl import Options, run

    options = Options(
        output_dir=args.output_dir,
        libraries=args.library or DEFAULT_LIBRARIES,
        dry_run=args.dry_run,
        show_browser=args.show_browser,
        refresh=args.refresh,
    )
    run(args.url, options)
