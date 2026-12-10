"""Index the audio files you already have and fuzzy-match tracks against them."""

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz

AUDIO = {".mp3", ".wav", ".flac", ".aif", ".aiff", ".m4a", ".aac", ".ogg", ".opus"}

NOISE = re.compile(
    r"free\s*(?:dl|d/l|download)|\bout\s+now\b|\bpremiere\b|\bofficial\s+(?:music\s+)?"
    r"(?:video|audio)\b|\boriginal\s+mix\b|\bsupported\s+by\b.*|\bm\s*v\d+(?:\.\d+)?\b"
    r"|\bv\d+\.\d+\b"
    # a different length of the same song, not a different version of it
    r"|\b(?:radio|extended)\s+(?:edit|version|mix)\b",
)
# Words that mean "this is not the original".
VERSION = {
    "remix", "rmx", "edit", "bootleg", "flip", "rework", "mashup", "refix", "vip",
    "version", "cover", "sped", "slowed", "nightcore", "instrumental", "acapella",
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


class Library:
    def __init__(self, roots: list[Path]) -> None:
        self.files: list[Path] = []
        for root in roots:
            for folder, _, names in os.walk(root):
                self.files += [
                    Path(folder, n) for n in names if os.path.splitext(n)[1].lower() in AUDIO
                ]

    def find(self, title: str, artist: str) -> tuple[str, Path | None]:
        """Best match: `("yes", path)`, `("maybe", path)` or `("no", None)`."""

        rank = {"yes": 2, "maybe": 1}
        best = (0, 0.0)
        result: tuple[str, Path | None] = ("no", None)
        for path in self.files:
            verdict, score = match_score(title, artist, path.stem)
            if verdict != "no" and (rank[verdict], score) > best:
                best = (rank[verdict], score)
                result = (verdict, path)
        return result
