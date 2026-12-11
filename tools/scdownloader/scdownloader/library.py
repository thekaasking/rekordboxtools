"""Index the audio files you already have and fuzzy-match tracks against them."""

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from mutagen import File as AudioFile
from mutagen import MutagenError
from rapidfuzz import fuzz

AUDIO = {".mp3", ".wav", ".flac", ".aif", ".aiff", ".m4a", ".aac", ".ogg", ".opus"}

NOISE = re.compile(
    r"free\s*(?:dl|d/l|download)|\bout\s+now\b|\bpremiere\b|\bofficial\s+(?:music\s+)?"
    r"(?:video|audio)\b|\boriginal\s+mix\b|\bsupported\s+by\b.*|\bm\s*v\d+(?:\.\d+)?\b"
    r"|\bv\d+\.\d+\b|\bdownload\s+for\s+full\s+version\b"
    # a different length of the same song, not a different version of it
    r"|\b(?:radio|extended)\s+(?:edit|version|mix)\b",
)
# Words that mean "this is not the original".
VERSION = {
    "remix", "rmx", "edit", "bootleg", "flip", "rework", "mashup", "refix", "vip",
    "version", "cover", "sped", "slowed", "nightcore", "instrumental", "acapella",
}
GENRES = {
    "trance", "techno", "house", "hardstyle", "club", "disco", "afro", "hard", "eurotrance",
    "bootytrance",
}
# Words that carry no identity.
FILLER = {
    "the", "a", "an", "and", "x", "ft", "feat", "featuring", "vs", "mix", "extended",
    "radio", "free", "dl", "download", "official", "audio", "video", "hq", "mp3", "wav",
    "up", "mash",
}


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("_", " ").replace("mash up", "mashup").replace("mash-up", "mashup")
    text = NOISE.sub(" ", text).replace("'", "").replace("’", "")
    return re.findall(r"[^\W_]+", text)


def _found(word: str, others: set[str]) -> bool:
    if word in others:
        return True
    return len(word) > 3 and any(fuzz.ratio(word, other) >= 82 for other in others)


def _coverage(wanted: set[str], others: set[str]) -> float:
    if not wanted:
        return 0.0
    return sum(_found(word, others) for word in wanted) / len(wanted)


@dataclass
class Name:
    all: set[str]
    core: set[str]  # identifying words
    version: set[str]
    credit: set[str]  # who made the remix/edit, e.g. "(X Remix)" -> {x}


def parse(text: str) -> Name:
    tokens = words(text)
    credit: set[str] = set()
    segments = re.findall(r"[(\[]([^)\]]*)[)\]]", text)
    segments += re.split(r"\s[-–—|]\s", re.sub(r"[(\[][^)\]]*[)\]]", " ", text))[1:]
    for segment in segments:
        inner = words(segment)
        if VERSION & set(inner):
            credit |= set(inner) - VERSION - FILLER
    version = VERSION & set(tokens)
    core = set(tokens) - VERSION - FILLER
    return Name(set(tokens), core, version, credit)


def match_score(title: str, artist: str, filename: str) -> tuple[str, float]:
    """Compare a track with a file or video name: `("yes" | "maybe" | "no", score)`."""

    track, file = parse(title), parse(filename)
    artists = set(words(artist)) - FILLER
    # The song's own words: not the artist's and not the remixer's.
    song = track.core - track.credit - artists or track.core
    if not song:
        return "no", 0.0

    forward = _coverage(song, file.all)
    backward = _coverage(file.core, track.all | artists)
    score = 0.7 * forward + 0.3 * backward
    if forward < 0.75 or backward < 0.35:
        return "no", score

    same_version = bool(track.version) == bool(file.version)
    credit_ok = _coverage(track.credit, file.all) >= 0.5 if track.credit else True
    other_credit = file.credit and _coverage(file.credit, track.all | artists) < 0.5
    # Short titles ("Levels") collide, so want the artist or remixer as well.
    someone = _coverage(artists | track.credit, file.all) > 0 or not artists
    distinctive = len(song) >= 3

    if (
        forward >= 0.85
        and backward >= 0.6
        and same_version
        and credit_ok
        and not other_credit
        and (someone or distinctive)
    ):
        return "yes", score
    return "maybe", score


def same_length(first: float, second: float) -> bool:
    return abs(first - second) <= max(2.0, 0.01 * max(first, second))


def confirmed_by_length(title: str, artist: str, filename: str) -> bool:
    """For an uncertain name match whose length is right: is the name close
    enough to call it the same track? Never across different remixers, and a
    remix only matches a file that names its maker (an original can easily be
    as long as a remix of it)."""

    track, file = parse(title), parse(filename)
    known = track.all | set(words(artist))
    if file.credit and _coverage(file.credit, known) < 0.5:
        return False
    if track.version:
        return _coverage(track.credit, file.all) > 0
    return not file.version


def is_artists_file(title: str, artist: str, filename: str) -> bool:
    """A file as the remixer named it, often shorter than the upload's title:
    "Verlangen (HUIJKIE remix) FINAL MASTER" for "Verlangen - Jesse Hoefnagels
    (HUIJKIE remix)". It must name the maker, say nothing the track doesn't,
    and include at least one word of the song itself."""

    track = parse(title)
    file = parse(re.sub(r"(?i)\bfinal\b|\bmaster\b|\(\d\)", " ", filename))
    artists = set(words(artist)) - FILLER
    # "(Wonbeat 'Hart In Trance' Remix)" credits neither the song nor a genre
    song_title = set(words(re.sub(r"[(\[][^)\]]*[)\]]", " ", title))) - artists
    maker = track.credit - song_title - GENRES or artists
    if not maker:
        return False
    # A file that doesn't call itself a remix must name every maker, or the
    # original passes for a mashup that credits its artist.
    needed = 1.0 if track.version and not file.version else 0.01
    if _coverage(maker, file.all) < needed:
        return False
    if _coverage(file.core, track.all | artists) < 1:
        return False
    return any(_found(word, file.all) for word in track.core - maker - artists)


class Library:
    def __init__(self, roots: list[Path]) -> None:
        self.files: list[Path] = []
        self._lengths: dict[Path, float | None] = {}
        for root in roots:
            for folder, _, names in os.walk(root):
                self.files += [
                    Path(folder, n) for n in names if os.path.splitext(n)[1].lower() in AUDIO
                ]

    def length(self, path: Path) -> float | None:
        """Seconds, or None if the file can't be read."""

        if path not in self._lengths:
            try:
                audio = AudioFile(path)
            except (MutagenError, OSError):
                audio = None
            self._lengths[path] = getattr(getattr(audio, "info", None), "length", None)
        return self._lengths[path]

    def find(
        self, title: str, artist: str, duration: float = 0, exclude: set[Path] = frozenset()
    ) -> tuple[str, Path | None]:
        """Best match: `("yes", path)`, `("maybe", path)` or `("no", None)`.

        Names pick the candidates. A matching length can confirm an uncertain
        one, and breaks ties between files."""

        rank = {"yes": 2, "maybe": 1}
        best = (0, False, 0.0)
        result: tuple[str, Path | None] = ("no", None)
        for path in self.files:
            verdict, score = match_score(title, artist, path.stem)
            if verdict != "yes" and is_artists_file(title, artist, path.stem):
                verdict = "yes"
            if verdict == "no" or path in exclude:
                continue
            length = self.length(path) if duration else None
            fits = length is not None and same_length(length, duration)
            if fits and verdict == "maybe" and confirmed_by_length(title, artist, path.stem):
                verdict = "yes"
            if (rank[verdict], fits, score) > best:
                best = (rank[verdict], fits, score)
                result = (verdict, path)
        return result
