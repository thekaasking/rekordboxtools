"""Changes waiting for rekordbox to close, kept on disk so none are lost."""

import copy
import json
import os
import threading
from pathlib import Path


class Pending:
    def __init__(self, file: Path):
        self.file = file
        self.lock = threading.Lock()
        try:
            self.changes = json.loads(file.read_text("utf-8"))
        except FileNotFoundError:
            self.changes = {}

    def set_rating(self, track, rating: int) -> None:
        with self.lock:
            # Kept even if it matches `track`, which may be out of date during a save.
            self._entry(track)["rating"] = rating
            self._save()

    def set_tag(self, track, tag_id: str, wanted: bool) -> None:
        with self.lock:
            self._entry(track).setdefault("tags", {})[tag_id] = wanted
            self._save()

    def view(self, track) -> tuple:
        """The rating and tags as they will be once saved."""
        with self.lock:
            entry = self.changes.get(track.id, {})
            tags = set(track.tags)
            for tag_id, wanted in entry.get("tags", {}).items():
                (tags.add if wanted else tags.discard)(tag_id)
            return entry.get("rating", track.rating), tags

    def copy(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.changes)

    def done(self, applied: dict) -> None:
        """Forget what was saved, but not what was changed again in the meantime."""
        with self.lock:
            dropped = False
            for track_id, saved in applied.items():
                entry = self.changes.get(track_id, {})
                if "rating" in entry and entry["rating"] == saved.get("rating"):
                    del entry["rating"]
                    dropped = True
                tags = entry.get("tags", {})
                for tag_id, wanted in saved.get("tags", {}).items():
                    if tags.get(tag_id) == wanted:
                        del tags[tag_id]
                        dropped = True
            if dropped:
                self._save()

    def prune(self, tracks: list) -> None:
        """Forget changes the library already has, such as a click that was taken back.

        `tracks` must be freshly read, and no save may be running.
        """
        waiting = self.copy()
        self.done(
            {
                t.id: {
                    "rating": t.rating,
                    "tags": {i: i in t.tags for i in waiting[t.id].get("tags", {})},
                }
                for t in tracks
                if t.id in waiting
            }
        )

    def _entry(self, track) -> dict:
        return self.changes.setdefault(track.id, {"title": track.title})

    def _save(self) -> None:
        self.changes = {
            k: v for k, v in self.changes.items() if "rating" in v or v.get("tags")
        }
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.changes, indent=2), "utf-8")
        os.replace(temp, self.file)
