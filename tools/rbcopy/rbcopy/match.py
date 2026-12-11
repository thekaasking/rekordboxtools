"""Which streamed tracks is this MP3, and what should it get from them?

Pure functions; nothing here touches a database.
"""

import re
from dataclasses import dataclass, field

from scdownloader.library import (
    FILLER,
    VERSION,
    confirmed_by_length,
    match_score,
    parse,
    words,
)


@dataclass
class Track:
    id: str
    title: str
    artist: str
    length: int  # seconds
    path: str = ""
    rating: int = 0
    color: str = ""  # colour id
    genre: str = ""  # genre id
    comment: str = ""
    tags: list[str] = field(default_factory=list)  # My Tag ids
    cues: list[dict] = field(default_factory=list)
    playlists: set[str] = field(default_factory=set)  # names, casefolded
    soundcloud: bool = False  # uploads there are often titled "Artist - Song"

    @property
    def has_metadata(self) -> bool:
        return bool(self.rating or self.color or self.comment or self.tags or self.cues)


@dataclass
class Match:
    target: Track
    sources: list[Track]  # certain matches, best first
    unsure: list[Track]  # similar, but not copied from


def lengths_agree(first: int, second: int) -> bool:
    return bool(first and second) and abs(first - second) <= max(2, round(0.01 * first))


def cues_fit(target: Track, source: Track) -> bool:
    """Cue points are positions in the audio: only for what is surely the same cut."""

    return bool(target.length and source.length) and abs(target.length - source.length) <= 1


def _names(track: Track) -> list[str]:
    stem = track.path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    names = [f"{track.artist} - {track.title}" if track.artist else track.title, track.title, stem]
    return [name for name in dict.fromkeys(names) if name]


def _people(track: Track) -> set[str]:
    """Words naming who made it: the artist, the remixer and, on SoundCloud, an
    "Artist - " prefix of the title."""

    artist = words(track.artist)
    if len(artist) > 2 and all(len(word) == 1 for word in artist):
        artist = ["".join(artist)]  # "t e s t p r e s s"
    found = set(artist) | parse(track.title).credit
    parts = re.split(r"\s[-–—]\s", track.title)
    # not in "Song - Somebody Remix" or "Song - Extended Mix": there it's the song
    after = set(words(parts[1])) if len(parts) > 1 else set()
    if track.soundcloud and after - FILLER and not after & VERSION:
        found |= set(words(parts[0]))
    # single letters ("D.O.E.", the "i" in a title) would match by accident
    return {word for word in found if len(word) > 1} - FILLER - VERSION - {"dj", "mc"}


def same_people(source: Track, target: Track, names: list[str]) -> bool:
    """Do the two share an artist or remixer? Equal titles are common ("Call My
    Name"). True when either side names nobody, as with a bare filename."""

    if words(source.artist) and words(source.artist) == words(target.artist):
        return True
    theirs, ours = _people(source), _people(target)
    if not theirs or not (ours or any(" - " in name for name in names)):
        return True
    everything = {word for name in names for word in words(name)}
    return bool(theirs & everything or ours & set(words(f"{source.artist} {source.title}")))


def _compare(source: Track, target: Track, names: list[str]) -> tuple[str, float]:
    close = lengths_agree(target.length, source.length)
    if close and words(source.title) == words(target.title):
        return "yes", 1.0
    best = ("no", 0.0)
    rank = {"no": 0, "maybe": 1, "yes": 2}
    for name in names:
        verdict, score = match_score(source.title, source.artist, name)
        if verdict == "maybe" and close and confirmed_by_length(source.title, source.artist, name):
            verdict = "yes"
        if (rank[verdict], score) > (rank[best[0]], best[1]):
            best = (verdict, score)
    return best


def match(targets: list[Track], sources: list[Track]) -> list[Match]:
    indexed = [(source, set(words(source.title)) - FILLER) for source in sources]
    results = []
    for target in targets:
        names = _names(target)
        present = {word for name in names for word in words(name)}
        found: list[tuple[tuple, Track]] = []
        unsure: list[tuple[float, Track]] = []
        for source, title_words in indexed:
            if not title_words & present:  # cheap filter before fuzzy matching
                continue
            verdict, score = _compare(source, target, names)
            if verdict == "yes" and not same_people(source, target, names):
                verdict = "maybe"
            if verdict == "yes":
                order = (
                    lengths_agree(target.length, source.length),
                    bool(target.playlists & source.playlists),
                    source.has_metadata,
                    score,
                )
                found.append((order, source))
            elif verdict == "maybe":
                unsure.append((score, source))
        found.sort(key=lambda item: item[0], reverse=True)
        unsure.sort(key=lambda item: item[0], reverse=True)
        # A copy of exactly this cut beats other cuts of the same song.
        if found and found[0][0][0]:
            found = [item for item in found if item[0][0]]
        results.append(
            Match(target, [s for _, s in found], [] if found else [s for _, s in unsure[:3]])
        )
    return results


@dataclass
class Change:
    """What an MP3 gets. Only empty values are filled; nothing is overwritten."""

    target: Track
    rating: int = 0
    color: str = ""
    genre: str = ""
    comment: str | None = None  # the source's, if the MP3 has none
    tags: list[str] = field(default_factory=list)  # to add
    cues: list[dict] = field(default_factory=list)
    cue_note: str = ""

    def __bool__(self) -> bool:
        return bool(
            self.rating or self.color or self.genre or self.comment or self.tags or self.cues
        )


def plan(result: Match, with_cues: bool = True) -> Change:
    target, sources = result.target, result.sources
    change = Change(target)

    def first(attribute: str):
        return next((getattr(s, attribute) for s in sources if getattr(s, attribute)), None)

    if not target.rating:
        change.rating = first("rating") or 0
    if not target.color:
        change.color = first("color") or ""
    if not target.genre:
        change.genre = first("genre") or ""
    if not target.comment:
        change.comment = first("comment")
    seen = set(target.tags)
    for source in sources:
        for tag in source.tags:
            if tag not in seen:
                seen.add(tag)
                change.tags.append(tag)

    with_points = [s for s in sources if s.cues]
    if with_cues and with_points:
        fitting = next((s for s in with_points if cues_fit(target, s)), None)
        if target.cues:
            change.cue_note = "cues not copied: the MP3 already has some"
        elif fitting is None:
            change.cue_note = (
                f"cues not copied: length differs ({with_points[0].length}s streamed, "
                f"{target.length}s MP3)"
            )
        else:
            change.cues = fitting.cues
    return change
