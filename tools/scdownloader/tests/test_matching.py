import pytest
from scdownloader import mp3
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
