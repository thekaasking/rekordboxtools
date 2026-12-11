"""Reading and writing the rekordbox database.

Same rules as rbtagger, whose helpers do the work: read from a snapshot copy;
write only while rekordbox is closed, after a backup, and check afterwards.
"""

import json
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pyrekordbox import MasterDatabase
from pyrekordbox.masterdb import models
from rbtagger import library as rb

from rbcopy.match import Change, Track

BACKUPS = Path(os.environ.get("APPDATA", "")) / "RekordboxCopy" / "backups"
CUE_FIELDS = (
    "InMsec", "InFrame", "InMpegFrame", "InMpegAbs", "OutMsec", "OutFrame", "OutMpegFrame",
    "OutMpegAbs", "Kind", "Color", "ColorTableIndex", "ActiveLoop", "Comment", "BeatLoopSize",
    "CueMicrosec",
)
FOLDER = 1  # DjmdPlaylist.Attribute


@dataclass
class Collection:
    streamed: list[Track]
    targets: list[Track]  # local tracks in playlists under the MP3 folder
    tag_names: dict[str, str]
    playlists: list[str]  # names found under the MP3 folder
    folder_found: bool


def _is_streamed(path: str) -> bool:
    # "soundcloud:tracks:1", "spotify:track:x"; a drive letter is a single character
    return len(path.split(":", 1)[0]) > 1 and ":" in path


def _alive(rows) -> list:
    return [row for row in rows if not row.rb_local_deleted]


def read(path: Path, folder: str) -> Collection:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as copy:
        for file in rb._database_files(path):
            shutil.copy2(file, copy)
        db = rb._open(Path(copy) / path.name)
        try:
            return _read(db, folder)
        finally:
            db.close()
            db.engine.dispose()


def _under_folder(playlists: dict, folder: str) -> tuple[set[str], bool]:
    """Ids of the playlists anywhere below a folder named `folder`."""

    def named(row) -> bool:
        return row.Attribute == FOLDER and row.Name.strip().casefold() == folder.casefold()

    found = any(named(row) for row in playlists.values())
    below = set()
    for row in playlists.values():
        parent, seen = playlists.get(row.ParentID), set()
        while parent is not None and parent.ID not in seen:
            if named(parent):
                below.add(row.ID)
                break
            seen.add(parent.ID)
            parent = playlists.get(parent.ParentID)
    return below, found


def _read(db: MasterDatabase, folder: str) -> Collection:
    playlists = {p.ID: p for p in _alive(db.get_playlist())}
    below, found = _under_folder(playlists, folder)
    member: dict[str, set[str]] = {}
    for song in _alive(db.get_playlist_songs()):
        if song.PlaylistID in playlists:
            member.setdefault(song.ContentID, set()).add(song.PlaylistID)
    tags: dict[str, list] = {}
    for link in _alive(db.get_my_tag_songs()):
        tags.setdefault(link.ContentID, []).append(link)
    cues: dict[str, list] = {}
    for cue in _alive(db.get_cue()):
        cues.setdefault(cue.ContentID, []).append(cue)
    names = {t.ID: t.Name for t in _alive(db.get_my_tag()) if t.ParentID != "root"}

    streamed, targets = [], []
    for row in _alive(db.get_content()):
        path = row.FolderPath or ""
        links = sorted(tags.get(row.ID, []), key=lambda link: link.created_at)
        mine = member.get(row.ID, set())
        is_stream = _is_streamed(path)
        if not is_stream and not mine & below:
            continue
        track = Track(
            id=row.ID,
            title=row.Title or "",
            artist=row.ArtistName or "",
            length=row.Length or 0,
            path=path if not is_stream else "",
            soundcloud=path.startswith("soundcloud:"),
            rating=row.Rating or 0,
            color="" if row.ColorID in (None, "", "0") else row.ColorID,
            genre=row.GenreID or "",
            comment=row.Commnt or "",
            tags=[link.MyTagID for link in links if link.MyTagID in names],
            cues=[{f: getattr(c, f) for f in CUE_FIELDS} for c in cues.get(row.ID, [])],
            playlists={
                playlists[i].Name.strip().casefold()
                for i in (mine & below if not is_stream else mine - below)
            },
        )
        (streamed if is_stream else targets).append(track)
    return Collection(
        streamed,
        targets,
        names,
        sorted(playlists[i].Name for i in below if playlists[i].Attribute != FOLDER),
        found,
    )


def comment_for(change: Change, names: dict[str, str]) -> str:
    """The MP3's comment afterwards, keeping a `/* tag / tag */` block in step."""

    before = [names[i] for i in change.target.tags]
    after = before + [names[i] for i in change.tags]
    if change.comment is None:
        comment = change.target.comment
        if not change.tags:
            return comment
        return rb.new_comment(comment, before, after) if rb.TAG_BLOCK.search(comment) else comment
    block = rb.TAG_BLOCK.search(change.comment)
    if not block:
        return change.comment
    # The source's block lists its own tags: rewrite it to the MP3's.
    listed = block["names"].split(" / ")
    return rb.new_comment(change.comment, listed, after)


def _stamp() -> str:
    now = datetime.now(UTC)
    return re.sub(r"(\.\d{3})\d{3}", r"\1", now.isoformat(timespec="microseconds"))


def _add_cues(db: MasterDatabase, row, cues: list[dict]) -> None:
    entries = []
    for cue in cues:
        cue_id = str(db.generate_unused_id(models.DjmdCue))
        values = {k: v for k, v in cue.items() if v is not None}
        identity = {
            "ID": cue_id,
            "ContentID": row.ID,
            "ContentUUID": row.UUID,
            "UUID": str(uuid.uuid4()),
        }
        db.add(models.DjmdCue.create(**identity, **values))
        stamp = _stamp()
        entries.append({**identity, **values, "created_at": stamp, "updated_at": stamp})

    # rekordbox also keeps the track's cues as JSON, one row per track
    text = json.dumps(entries, separators=(",", ":"), ensure_ascii=False)
    summary = db.session.query(models.ContentCue).filter_by(ContentID=row.ID).first()
    if summary is None:
        db.add(
            models.ContentCue.create(
                ID=row.UUID,
                ContentID=row.ID,
                Cues=text,
                rb_cue_count=len(entries),
                UUID=str(uuid.uuid4()),
            )
        )
    else:
        summary.Cues = text
        summary.rb_cue_count = len(entries)


def _edit(db: MasterDatabase, changes: list[Change], names: dict[str, str]) -> None:
    for change in changes:
        row = db.get_content(ID=change.target.id)
        if row is None or _is_streamed(row.FolderPath or ""):
            raise rb.WriteError(f"Not a local track any more: {change.target.title}")
        if change.rating:
            row.Rating = change.rating
        if change.color:
            row.ColorID = change.color
        if change.genre:
            row.GenreID = change.genre
        comment = comment_for(change, names)
        if comment != (row.Commnt or ""):
            row.Commnt = comment
        for tag in change.tags:
            db.add(
                models.DjmdSongMyTag.create(
                    ID=str(uuid.uuid4()),
                    MyTagID=tag,
                    ContentID=row.ID,
                    UUID=str(uuid.uuid4()),
                )
            )
        if change.cues:
            _add_cues(db, row, change.cues)


def _verify(db: MasterDatabase, changes: list[Change]) -> None:
    for change in changes:
        row = db.get_content(ID=change.target.id)
        tags = {t.MyTagID for t in _alive(db.get_my_tag_songs(ContentID=row.ID))}
        cues = _alive(db.get_cue(ContentID=row.ID))
        if (
            (change.rating and row.Rating != change.rating)
            or not set(change.tags) <= tags
            or len(cues) < len(change.cues)
        ):
            raise rb.WriteError("What was saved is not what was asked for")


def write(
    path: Path,
    changes: list[Change],
    names: dict[str, str],
    backups: Path = BACKUPS,
    is_running=rb.rekordbox_running,
) -> Path:
    """Apply all changes in one commit; returns the backup folder. On any
    problem the database is left as it was."""

    if is_running():
        raise rb.WriteError("rekordbox is running: close it first")
    backup = rb.back_up(path, backups)
    db = rb._open(path)
    committing = False
    try:
        rb._check(db)
        _edit(db, changes, names)
        if is_running():
            raise rb.WriteError("rekordbox was started while saving")
        committing = True
        db.commit()
        db.close()
        db.engine.dispose()
        db = rb._open(path)
        rb._check(db)
        _verify(db, changes)
    except Exception as error:
        db.session.rollback()
        db.close()
        db.engine.dispose()
        if committing and not is_running():
            rb._restore(path, backup)
        raise rb.WriteError(f"{error} (backup: {backup})") from error
    db.close()
    db.engine.dispose()
    return backup
