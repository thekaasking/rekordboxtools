"""What is remembered between runs, in two JSON files.

- decisions.json: your own judgements ("I have this", "skip", "wrong match").
- cache.json: track pages and checked links, so a rerun is quick. Safe to delete.
"""

import json
import os
import time
from dataclasses import asdict
from pathlib import Path

from scdownloader.soundcloud import Track

# Artists add and remove free downloads, so cached pages don't live forever.
MAX_AGE = 7 * 24 * 3600


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        pass
    # Unreadable: set it aside rather than overwrite what might be your marks.
    backup = path.with_suffix(".bad")
    os.replace(path, backup)
    print(f"Warning: {path.name} was unreadable; moved to {backup}")
    return {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)  # never leaves a half-written file


class Decisions:
    """Per track URL: a mark ("have" or "skip") and files that are not it."""

    def __init__(self, folder: Path) -> None:
        self._path = folder / "decisions.json"
        self._data = _load(self._path)

    def mark(self, url: str) -> str:
        return self._data.get(url, {}).get("mark", "")

    def rejected(self, url: str) -> set[Path]:
        return {Path(p) for p in self._data.get(url, {}).get("rejected", [])}

    def set_mark(self, url: str, mark: str) -> None:
        self._data.setdefault(url, {})["mark"] = mark
        _save(self._path, self._data)

    def reject(self, url: str, file: Path | None) -> None:
        """This file is not that track (and you don't have it after all)."""

        entry = self._data.setdefault(url, {})
        entry.pop("mark", None)
        if file and str(file) not in entry.setdefault("rejected", []):
            entry["rejected"].append(str(file))
        _save(self._path, self._data)

    def forget(self, url: str) -> None:
        if self._data.pop(url, None) is not None:
            _save(self._path, self._data)


class Cache:
    def __init__(self, folder: Path, refresh: bool = False) -> None:
        self._path = folder / "cache.json"
        data = _load(self._path)
        oldest = time.time() - MAX_AGE

        def fresh(entries: dict) -> dict:
            if refresh:
                return {}
            return {k: v for k, v in entries.items() if v.get("at", 0) > oldest}

        self._tracks = fresh(data.get("tracks", {}))
        self.links: dict[str, dict] = fresh(data.get("links", {}))  # see LinkResolver

    def track(self, url: str) -> Track | None:
        entry = self._tracks.get(url)
        if entry is None:
            return None
        try:
            return Track(**entry["track"])
        except (KeyError, TypeError):  # written by an older version
            return None

    def add_track(self, track: Track) -> None:
        self._tracks[track.url] = {"at": time.time(), "track": asdict(track)}

    def save(self) -> None:
        _save(self._path, {"tracks": self._tracks, "links": self.links})
