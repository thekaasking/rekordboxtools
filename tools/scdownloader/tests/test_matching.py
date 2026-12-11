import wave

import pytest
from scdownloader import mp3, report
from scdownloader.freedl import Verdict
from scdownloader.library import Library, match_score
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
