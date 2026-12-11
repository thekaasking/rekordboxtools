import wave

import pytest
from scdownloader import mp3, repl, report, store
from scdownloader.freedl import Link, Verdict
from scdownloader.library import Library, is_artists_file, match_score
from scdownloader.soundcloud import Track, clean_url


@pytest.mark.parametrize(
    "title, artist, filename",
    [
        ("Fine Night", "Cloonee", "Cloonee - Fine Night"),
        ("Silverland - Turn It Up (Radio Edit)", "Silverland", "Silverland - Turn It Up"),
        ("Cloonee - Fine Night [FREE DOWNLOAD]", "Some Label", "Cloonee - Fine Night"),
        ("Beauty And A Beat (Valexus Remix)", "Valexus", "beauty-and-a-beat-valexus-remix"),
        ("Cher - Believe (DJ Bo Remix)", "DJ Bo", "Cher, DJ Bo - Believe - DJ Bo Remix"),
        ("Beyoncé - Crazy In Love remix", "x", "Beyonce - Crazy In Love remix"),
    ],
)
def test_same_track(title, artist, filename):
    assert match_score(title, artist, filename)[0] == "yes"


@pytest.mark.parametrize(
    "title, artist, filename",
    [
        # remix wanted, only the original on disk, and the reverse
        ("Believe (DJ Bo Remix)", "DJ Bo", "Cher - Believe"),
        ("Believe", "Cher", "Cher - Believe remix"),
        # somebody else's remix
        ("Cher - Believe (DJ Bo Remix)", "DJ Bo", "Cher - Believe (Other Guy Remix)"),
        ("Levels", "Avicii", "Somebody - Levels"),
        ("Fine Night", "Cloonee", "Cloonee - Another Song"),
    ],
)
def test_not_the_same_track(title, artist, filename):
    assert match_score(title, artist, filename)[0] != "yes"


def test_library_walks_subfolders(tmp_path):
    (tmp_path / "House").mkdir()
    (tmp_path / "House" / "Cloonee - Fine Night.mp3").touch()
    (tmp_path / "notes.txt").touch()
    library = Library([tmp_path, tmp_path / "missing"])
    assert len(library.files) == 1
    assert library.find("Fine Night", "Cloonee")[0] == "yes"
    assert library.find("Something Else", "Nobody") == ("no", None)


def _wav(path, seconds):
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(1)
        audio.setframerate(100)
        audio.writeframes(bytes(100 * seconds))


@pytest.mark.parametrize(
    "title, artist, filename, seconds, expected",
    [
        # uncertain name, right length: confirmed
        ("MARCO B - DROMEN ZIJN BEDROG (NORA TRANCE EDIT)", "NORA",
         "Marco Borsato - Dromen Zijn Bedrog (NORA Trance Edit)", 200, "yes"),
        # same name, other length: stays uncertain
        ("MARCO B - DROMEN ZIJN BEDROG (NORA TRANCE EDIT)", "NORA",
         "Marco Borsato - Dromen Zijn Bedrog (NORA Trance Edit)", 260, "maybe"),
        # an original as long as the remix is still not the remix
        ("Als Jij Langsloopt (Ramirez Trance Remix)", "Ramirez",
         "Gers Pardoel - Als Jij Langsloopt", 200, "maybe"),
        # somebody else's remix of the same length
        ("Boef - Habiba (DJ Turg Remix)", "DJ Turg",
         "boef---habiba-jixxx-fix-remix", 200, "maybe"),
    ],
)
def test_length_confirms_only_safe_matches(tmp_path, title, artist, filename, seconds, expected):
    _wav(tmp_path / f"{filename}.wav", seconds)
    assert Library([tmp_path]).find(title, artist, 200)[0] == expected


def test_report_lists_owned_tracks_with_doubtful_ones_first(tmp_path):
    def item(title, length):
        track = Track("https://soundcloud.com/a/b", title, "A", "A", 200)
        return report.Item(track, Verdict("none", []), "yes", tmp_path / f"{title}.mp3", length)

    report.write(tmp_path / "set", "set", [item("Fine", 200), item("Odd", 300)])
    text = (tmp_path / "set" / "free-downloads.md").read_text(encoding="utf-8")
    assert report.OWNED in text
    assert text.index("A - Odd") < text.index("A - Fine")
    assert "LENGTHS DIFFER: file 5:00, track 3:20" in text


def test_youtube_pick_needs_version_and_length():
    track = Track("u", "Believe (DJ Bo Remix)", "DJ Bo", "DJ Bo", 200)
    entries = [
        {"title": "Cher - Believe", "duration": 200},
        {"title": "Believe (DJ Bo Remix)", "duration": 320},
        {"title": "DJ Bo - Believe (DJ Bo Remix)", "duration": 201},
    ]
    assert mp3.pick(track, entries) is entries[2]
    assert mp3.pick(track, entries[:2]) is None


def test_names_and_urls():
    track = Track("u", "A/B: Song [Free DL]", "Me", "Me", 1)
    assert mp3.file_name(track) == "Me - A_B_ Song"
    track.title = "Song (X Remix) Free DL Download"
    assert mp3.file_name(track) == "Me - Song (X Remix)"
    assert (
        clean_url("https://m.soundcloud.com/a/sets/b/s-XyZ?si=1")
        == "https://soundcloud.com/a/sets/b/s-XyZ"
    )


def _session(tmp_path):
    library = tmp_path / "library"
    library.mkdir()
    (library / "Cloonee - Fine Night.mp3").touch()
    tracks = [
        Track("https://soundcloud.com/a/fine", "Fine Night", "Cloonee", "Cloonee", 200),
        Track("https://soundcloud.com/a/other", "Other Song", "Nobody", "Nobody", 200),
    ]
    files, decisions = Library([library]), store.Decisions(tmp_path / "state")
    free = Verdict("free", [Link("https://hypeddit.com/x/y", "gate")])
    items = [repl.make_item(n, t, free, files, decisions) for n, t in enumerate(tracks, 1)]
    return repl.Session("u", "set", tmp_path / "set", items, files, decisions)


def test_marks_are_applied_remembered_and_undone(tmp_path):
    session = _session(tmp_path)
    assert [i.local for i in session.items] == ["yes", "no"]

    repl.apply_mark(session, "missing", [1])  # that file is not this track
    repl.apply_mark(session, "have", [2])
    assert [i.local for i in session.items] == ["no", "yes"]
    saved = store.Decisions(tmp_path / "state")  # as the next run sees it
    assert saved.mark("https://soundcloud.com/a/other") == "have"
    assert saved.rejected("https://soundcloud.com/a/fine")

    repl.apply_mark(session, "skip", [2])
    assert session.items[1].skip and report.owned(session.items) == []
    repl.apply_mark(session, "forget", [1, 2])
    assert [i.local for i in session.items] == ["yes", "no"]


def test_open_goes_through_free_links_in_batches(tmp_path, monkeypatch):
    session = _session(tmp_path)
    repl.apply_mark(session, "missing", [1])
    opened = []
    monkeypatch.setattr(repl.webbrowser, "open", opened.append)
    repl.open_next(session, 1)
    assert session.opened == {"https://soundcloud.com/a/fine"}
    repl.open_next(session, 5)
    assert session.opened == {"https://soundcloud.com/a/fine", "https://soundcloud.com/a/other"}
    assert len(opened) == 2


def test_parse_numbers():
    assert repl.parse_numbers(["3", "7-9", "#12,14"]) == [3, 7, 8, 9, 12, 14]
    with pytest.raises(ValueError):
        repl.parse_numbers(["9-7"])


def test_cache_round_trip_refresh_and_bad_file(tmp_path):
    cache = store.Cache(tmp_path)
    track = Track("https://soundcloud.com/a/b", "T", "A", "A", 1.5)
    cache.add_track(track)
    cache.save()
    assert store.Cache(tmp_path).track(track.url) == track
    assert store.Cache(tmp_path, refresh=True).track(track.url) is None

    (tmp_path / "decisions.json").write_text("not json", encoding="utf-8")
    assert store.Decisions(tmp_path).mark(track.url) == ""
    assert (tmp_path / "decisions.bad").exists()


def test_log_says_where_each_file_is(tmp_path, monkeypatch):
    monkeypatch.setattr(report.Path, "home", lambda: tmp_path)
    file = tmp_path / "Music" / "DJ" / "House" / "Song.mp3"
    track = Track("u", "Song", "A", "A", 200)
    item = report.Item(track, Verdict("none", []), "yes", file, number=3)
    assert report.folders([item]) == [(str(file.parent.relative_to(tmp_path / "Music")), 1)]
    text = report.write_log(tmp_path, "url", [item]).read_text(encoding="utf-8")
    assert str(file.relative_to(tmp_path / "Music")) in text


@pytest.mark.parametrize(
    "title, artist, filename, expected",
    [
        ("Verlangen - Jesse Hoefnagels (HUIJKIE remix)", "HUIJKIE",
         "Verlangen (HUIJKIE remix) FINAL MASTER", True),
        ("Camila Cabella - Havana (YSM Remix) (Pitched-1)", "YSM",
         "havana (YSM Remix) Final Master", True),
        ("ZWOELE ZOMERNACHTEN - (NORA TRANCE MIX)", "NORA", "ZWOELE ZOMERNACHTEN - NORA", True),
        # another song by the same pair
        ("Look Alive - Drake (HUIJKIE remix)", "HUIJKIE", "Drake - Toosie Slide (HUIJKIE)", False),
        # the original, or somebody else's version
        ("Cher - Believe (DJ Bo Remix)", "Cher", "Cher - Believe", False),
        ("Habiba x Love Me Again (Boef & John Newman mashup)", "WELDR",
         "John Newman - Love Me Again", False),
        ("Hart In Brand (Wonbeat & Purpose 'Hart In Trance' Remix)", "S10, Froukje",
         "Froukje, S10 - Hart In Brand", False),
        ("Samba De Schanero - (eurodance2000, TYSK Edit)", "eurodance2000, tysk",
         "Eurodance2000, Tysk - De Schanero", True),
        ("EIMCO MASHUP - BRAINROT x CRUSH (Yellow Claw) [download for full version]", "EIMCO",
         "EIMCO MASHUP - BRAINROT x CRUSH", True),
        ("Toen Jij Zei Hello (Tim Hox Edit)", "Juke Hox", "Antoon - Toen Jij Zei Hello (1)", False),
    ],
)
def test_the_remixers_own_filename(title, artist, filename, expected):
    assert is_artists_file(title, artist, filename) is expected
