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
            entry = self._entry(track)
            if rating == track.rating:
                entry.pop("rating", None)
            else:
                entry["rating"] = rating
            self._save()

    def set_tag(self, track, tag_id: str, wanted: bool) -> None:
        with self.lock:
            tags = self._entry(track).setdefault("tags", {})
            if wanted == (tag_id in track.tags):
                tags.pop(tag_id, None)
            else:
                tags[tag_id] = wanted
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
            for track_id, entry in applied.items():
                if self.changes.get(track_id) == entry:
                    del self.changes[track_id]
            self._save()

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
