"""Everything that touches a rekordbox database.

Rules, in order of importance:
  * Reading happens on a snapshot copy, never on the real master.db.
  * Writing happens only while rekordbox is closed, after a backup, and is checked afterwards.
  * Only ratings, My Tag links and the My Tag block of a comment are ever changed.
"""

import os
import re
import shutil
import tempfile
import uuid
import warnings
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pyrekordbox import MasterDatabase
from pyrekordbox.masterdb import models
from pyrekordbox.utils import get_rekordbox_pid
from sqlalchemy import text

DEFAULT_LIBRARY = Path(os.environ.get("APPDATA", "")) / "Pioneer" / "rekordbox" / "master.db"
SOUNDCLOUD_PREFIX = "soundcloud:tracks:"
# rekordbox's "add My Tag to comments" block, always at the end: "<your text> /* A / B */"
TAG_BLOCK = re.compile(r" /\* (?P<names>(?:(?!/\*).)*) \*/$", re.DOTALL)
KEEP_RECENT = 20
KEEP_DAYS = 14


class WriteError(Exception):
    pass


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artist: str
    length: int
    rating: int
    tags: frozenset
    bpm: float = 0.0
    key: str = ""
    genre: str = ""


@dataclass(frozen=True)
class TagGroup:
    name: str
    tags: list  # [(tag id, name)] in rekordbox's order


@dataclass(frozen=True)
class Snapshot:
    tracks: list
    groups: list


def rekordbox_running() -> bool:
    return bool(get_rekordbox_pid())


def library_stamp(path: Path) -> tuple:
    """Changes whenever the database does."""
    files = [path, path.with_name(path.name + "-wal")]
    return tuple((f.stat().st_mtime_ns, f.stat().st_size) if f.exists() else None for f in files)


def _database_files(path: Path) -> list:
    return [f for f in (path.with_name(path.name + s) for s in ("", "-wal", "-shm")) if f.exists()]


def _open(path: Path) -> MasterDatabase:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        db = MasterDatabase(path=path)
    # We never edit playlists, and saving must not rewrite masterPlaylists6.xml.
    db.playlist_xml = None
    return db


def read_snapshot(path: Path) -> Snapshot:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for file in _database_files(path):
            shutil.copy2(file, folder)
        db = _open(Path(folder) / path.name)
        try:
            return _snapshot(db)
        finally:
            db.close()
            db.engine.dispose()


def _snapshot(db: MasterDatabase) -> Snapshot:
    links = {}
    for link in db.get_my_tag_songs():
        if not link.rb_local_deleted:
            links.setdefault(link.ContentID, set()).add(link.MyTagID)
    tracks = [
        Track(
            id=row.ID,
            title=row.Title or "",
            artist=row.ArtistName or "",
            length=row.Length or 0,
            rating=row.Rating or 0,
            tags=frozenset(links.get(row.ID, ())),
            bpm=(row.BPM or 0) / 100,  # stored in hundredths
            key=row.KeyName or "",
            genre=row.GenreName or "",
        )
        for row in db.get_content()
        if (row.FolderPath or "").startswith(SOUNDCLOUD_PREFIX) and not row.rb_local_deleted
    ]
    rows = sorted((t for t in db.get_my_tag() if not t.rb_local_deleted), key=lambda t: t.Seq or 0)
    groups = [
        TagGroup(g.Name, [(t.ID, t.Name) for t in rows if t.ParentID == g.ID])
        for g in rows
        if g.ParentID == "root"
    ]
    return Snapshot(tracks, groups)


def _norm(value: str) -> str:
    return " ".join(value.split()).casefold()


def find_track(tracks: list, title: str, artist: str = "", length: int = 0):
    """The one SoundCloud track this is, or None. Never guesses between two."""
    found = [t for t in tracks if _norm(t.title) == _norm(title)]
    # A title alone is not enough: another song can share it. The length must agree, or, when
    # either side has none, the artist.
    found = [
        t
        for t in found
        if (abs(t.length - length) <= 2 if t.length and length else _norm(t.artist) == _norm(artist))
    ]
    if len(found) > 1:
        found = [t for t in found if _norm(t.artist) == _norm(artist)]
    return found[0] if len(found) == 1 else None


def new_comment(comment: str, before: list, after: list) -> str:
    """The comment once the track's tag names go from `before` to `after`.

    Only a block that lists exactly the current tags is rewritten. Anything else was typed or
    imported by someone, and is left as it is.
    """
    match = TAG_BLOCK.search(comment)
    if match:
        if sorted(match["names"].split(" / ")) != sorted(before):
            return comment
        base, order = comment[: match.start()], match["names"].split(" / ")
    else:
        if before:
            return comment
        base, order = comment, []
    remaining = list(after)
    names = []
    for name in order + after:
        if name in remaining:
            remaining.remove(name)
            names.append(name)
    return f"{base} /* {' / '.join(names)} */" if names else base


def back_up(path: Path, folder: Path) -> Path:
    target = folder / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target.mkdir(parents=True)
    for file in _database_files(path):
        shutil.copy2(file, target)
    _prune(folder)
    return target


def _prune(folder: Path) -> None:
    """Keep the newest backups, and the first of each recent day."""
    backups = sorted(p for p in folder.iterdir() if p.is_dir())
    first_of_day = {}
    for backup in backups:
        first_of_day.setdefault(backup.name[:8], backup)
    keep = set(backups[-KEEP_RECENT:]) | set(list(first_of_day.values())[-KEEP_DAYS:])
    for backup in backups:
        if backup not in keep:
            shutil.rmtree(backup, ignore_errors=True)


def _restore(path: Path, backup: Path) -> None:
    for suffix in ("-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    for file in backup.iterdir():
        shutil.copy2(file, path.parent / file.name)


def _check(db: MasterDatabase) -> None:
    result = db.session.execute(text("PRAGMA quick_check")).scalar()
    if result != "ok":
        raise WriteError(f"The database failed its integrity check: {result}")


def apply_changes(path: Path, changes: dict, backups: Path, is_running=rekordbox_running) -> None:
    """Write `changes` ({track id: {"rating": int, "tags": {tag id: bool}}}) in one commit.

    Tracks and tags that no longer exist are skipped. Raises WriteError, with the database as it
    was, if anything is wrong.
    """
    if is_running():
        raise WriteError("rekordbox is running")
    backup = back_up(path, backups)
    db = _open(path)
    committing = False
    try:
        _check(db)
        expected = _edit(db, changes)
        if is_running():
            raise WriteError("rekordbox was started while saving")
        committing = True
        db.commit()
        db.close()
        db.engine.dispose()

        db = _open(path)
        _check(db)
        saved = {t.ID for t in db.get_my_tag()}
        for content_id, (rating, tags) in expected.items():
            row = db.get_content(ID=content_id)
            links = {l.MyTagID for l in _links(db, content_id)}
            if (row.Rating or 0) != rating or links & saved != tags:
                raise WriteError("What was saved is not what was asked for")
    except Exception as error:
        db.session.rollback()
        db.close()
        db.engine.dispose()
        if committing and not is_running():
            _restore(path, backup)
        raise WriteError(f"{error} (backup: {backup})") from error
    db.close()
    db.engine.dispose()


def _links(db: MasterDatabase, content_id: str) -> list:
    return [l for l in db.get_my_tag_songs(ContentID=content_id) if not l.rb_local_deleted]


def _edit(db: MasterDatabase, changes: dict) -> dict:
    names = {t.ID: t.Name for t in db.get_my_tag() if t.ParentID != "root"}
    expected = {}
    for content_id, change in changes.items():
        row = db.get_content(ID=content_id)
        if row is None or not (row.FolderPath or "").startswith(SOUNDCLOUD_PREFIX):
            continue
        links = _links(db, content_id)
        links.sort(key=lambda l: l.created_at)
        before = [l.MyTagID for l in links if l.MyTagID in names]
        after = list(before)

        rating = change.get("rating")
        if rating is not None and rating != (row.Rating or 0):
            if rating not in range(6):
                raise WriteError(f"Not a rating: {rating}")
            row.Rating = rating

        for tag_id, wanted in change.get("tags", {}).items():
            if tag_id not in names or wanted == (tag_id in after):
                continue
            if wanted:
                db.add(
                    models.DjmdSongMyTag.create(
                        ID=str(uuid.uuid4()),
                        MyTagID=tag_id,
                        ContentID=content_id,
                        UUID=str(uuid.uuid4()),
                    )
                )
                after.append(tag_id)
            else:
                for link in links:
                    if link.MyTagID == tag_id:
                        db.delete(link)
                after.remove(tag_id)

        if after != before:
            old = row.Commnt or ""
            new = new_comment(old, [names[i] for i in before], [names[i] for i in after])
            if new != old:
                row.Commnt = new
        expected[content_id] = (row.Rating or 0, set(after))
    return expected
