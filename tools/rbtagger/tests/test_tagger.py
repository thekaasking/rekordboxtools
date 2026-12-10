"""Run with: uv run pytest tools/rbtagger

The database tests work on a temporary copy of your library and are skipped without one.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from rbtagger import library
from rbtagger.library import Track, apply_changes, find_track, new_comment, read_snapshot
from rbtagger.pending import Pending


def closed():
    return False


class Comments(unittest.TestCase):
    def test_add_append_remove(self):
        self.assertEqual(new_comment("", [], ["A"]), " /* A */")
        self.assertEqual(new_comment("x /* B / A */", ["A", "B"], ["A", "B", "C"]), "x /* B / A / C */")
        self.assertEqual(new_comment("x /* A */", ["A"], []), "x")

    def test_foreign_block_is_left_alone(self):
        self.assertEqual(new_comment(" /* ID's / Crew */", [], ["A"]), " /* ID's / Crew */")


class Matching(unittest.TestCase):
    def test_never_guesses(self):
        a = Track("1", "Song", "A", 100, 0, frozenset())
        b = Track("2", "Song", "B", 200, 0, frozenset())
        self.assertEqual(find_track([a, b], " song ", "", 200), b)
        self.assertIsNone(find_track([a, b], "Song"))
        self.assertIsNone(find_track([a], "Other"))

    def test_title_alone_is_not_enough(self):
        a = Track("1", "Intro", "A", 95, 0, frozenset())
        self.assertIsNone(find_track([a], "Intro", "B", 312))
        self.assertEqual(find_track([a], "Intro", "B", 96), a)
        self.assertEqual(find_track([a], "Intro", "a", 0), a)
        self.assertIsNone(find_track([a], "Intro", "B", 0))


class Queue(unittest.TestCase):
    def test_persists_and_cancels(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "p.json"
            track = Track("1", "Song", "A", 100, 2, frozenset())
            queue = Pending(file)
            queue.set_rating(track, 4)
            queue.set_tag(track, "t", True)
            self.assertEqual(Pending(file).view(track), (4, {"t"}))
            queue.set_rating(track, 2)
            queue.set_tag(track, "t", False)
            queue.prune([track])
            self.assertEqual(Pending(file).changes, {})

    def test_undo_during_a_save_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Track("1", "Song", "A", 100, 0, frozenset())
            queue = Pending(Path(folder) / "p.json")
            queue.set_rating(old, 4)
            queue.set_tag(old, "t", True)
            queue.set_tag(old, "u", True)
            saving = queue.copy()
            queue.set_rating(old, 0)
            queue.set_tag(old, "t", False)
            queue.done(saving)
            saved = Track("1", "Song", "A", 100, 4, frozenset({"t", "u"}))
            queue.prune([saved])
            self.assertEqual(queue.view(saved), (0, {"u"}))
            self.assertEqual(queue.changes["1"], {"title": "Song", "rating": 0, "tags": {"t": False}})


@unittest.skipUnless(library.DEFAULT_LIBRARY.is_file(), "no rekordbox library")
class Database(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "master.db"
        shutil.copy2(library.DEFAULT_LIBRARY, self.path)

    def pick(self):
        snapshot = read_snapshot(self.path)
        track = next(t for t in snapshot.tracks if not t.tags and not t.rating)
        return track, snapshot.groups[-1].tags[0][0]

    def reread(self, track):
        return next(t for t in read_snapshot(self.path).tracks if t.id == track.id)

    def test_add_then_remove(self):
        track, tag = self.pick()
        before = read_snapshot(self.path)
        apply_changes(self.path, {track.id: {"rating": 4, "tags": {tag: True}}}, self.folder / "b", closed)
        after = self.reread(track)
        self.assertEqual((after.rating, after.tags), (4, {tag}))
        apply_changes(self.path, {track.id: {"rating": 0, "tags": {tag: False}}}, self.folder / "b", closed)
        self.assertEqual(read_snapshot(self.path), before)

    def test_deleted_link_does_not_count(self):
        track, tag = self.pick()
        apply_changes(self.path, {track.id: {"tags": {tag: True}}}, self.folder / "b", closed)
        db = library._open(self.path)
        next(iter(db.get_my_tag_songs(ContentID=track.id))).rb_local_deleted = 1
        db.commit()
        db.close()
        db.engine.dispose()
        self.assertEqual(self.reread(track).tags, set())
        apply_changes(self.path, {track.id: {"tags": {tag: True}}}, self.folder / "b", closed)
        self.assertEqual(self.reread(track).tags, {tag})

    def test_running_rekordbox_blocks_writing(self):
        track, _ = self.pick()
        original = self.path.read_bytes()
        with self.assertRaises(library.WriteError):
            apply_changes(self.path, {track.id: {"rating": 1}}, self.folder / "b", lambda: True)
        self.assertEqual(self.path.read_bytes(), original)

    def test_bad_value_changes_nothing(self):
        track, _ = self.pick()
        with self.assertRaises(library.WriteError):
            apply_changes(self.path, {track.id: {"rating": 9}}, self.folder / "b", closed)
        self.assertEqual(self.reread(track).rating, 0)

    def test_failed_commit_check_restores_the_backup(self):
        track, _ = self.pick()
        original = self.path.read_bytes()
        calls = []
        real = library._check

        def fail_second(db):
            calls.append(1)
            if len(calls) == 2:
                raise library.WriteError("boom")
            real(db)

        library._check = fail_second
        self.addCleanup(setattr, library, "_check", real)
        with self.assertRaises(library.WriteError):
            apply_changes(self.path, {track.id: {"rating": 3}}, self.folder / "b", closed)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
