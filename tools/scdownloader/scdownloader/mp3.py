"""Get an MP3 from YouTube for a track with no free download.

Only a video that matches the title, the version and the length is accepted: a
wrong edit in a DJ set is worse than a missing track.
"""

import re
import shutil
from pathlib import Path

from mutagen.easyid3 import EasyID3
from yt_dlp import YoutubeDL

from scdownloader.library import match_score
from scdownloader.soundcloud import Track

SEARCH_RESULTS = 8


class NoMatch(Exception):
    pass


def _options() -> dict:
    options: dict = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
    # YouTube needs a JavaScript runtime; yt-dlp only looks for Deno by default.
    runtimes = {name: {} for name in ("deno", "node") if shutil.which(name)}
    if runtimes:
        options["js_runtimes"] = runtimes
    return options


def file_name(track: Track) -> str:
    title = re.sub(
        r"[\[(]?\s*free\s*(?:(?:dl|download)\b\s*)+[\])]?", " ", track.title, flags=re.IGNORECASE
    )
    # "Artist - Title" uploads already name the artist.
    name = title if " - " in title else f"{track.artist} - {title}"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    return " ".join(name.split()).strip(" .-_")[:150] or "track"


def pick(track: Track, entries: list[dict]) -> dict | None:
    allowed = max(5.0, track.duration * 0.03)
    good = []
    for entry in entries:
        length = entry.get("duration")
        if not length or abs(length - track.duration) > allowed:
            continue
        title = entry.get("title") or ""
        channel = (entry.get("channel") or "").removesuffix(" - Topic")
        # Auto-generated uploads title the video with the song name alone.
        scores = [
            match_score(track.title, track.artist, name)
            for name in (title, f"{channel} - {title}")
        ]
        score = max((s for verdict, s in scores if verdict == "yes"), default=None)
        if score is not None:
            good.append((score, -abs(length - track.duration), entry))
    return max(good, key=lambda item: item[:2])[2] if good else None


def download(track: Track, target_dir: Path) -> Path:
    query = f"ytsearch{SEARCH_RESULTS}:{track.artist} {track.title}"
    with YoutubeDL({**_options(), "extract_flat": True}) as ydl:
        entries = ydl.extract_info(query, download=False).get("entries") or []
    entry = pick(track, entries)
    if entry is None:
        raise NoMatch("no YouTube video with the same version and length")

    stem = file_name(track)
    options = {
        **_options(),
        "format": "bestaudio/best",
        "outtmpl": str(target_dir / stem).replace("%", "%%") + ".%(ext)s",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "320"}
        ],
    }
    with YoutubeDL(options) as ydl:
        ydl.download([entry["url"]])
    path = target_dir / f"{stem}.mp3"
    if not path.exists():
        raise NoMatch("download produced no MP3")

    tags = EasyID3()
    tags["title"] = track.title
    tags["artist"] = track.artist
    tags.save(path)
    return path
