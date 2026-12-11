"""The database test works on a temporary copy of your library and is skipped without one."""

import json
import shutil
import wave

import pytest
from rbcopy import rekordbox
from rbcopy.match import Track, match, plan
from rbtagger import library as rb

CUE = dict.fromkeys(rekordbox.CUE_FIELDS, 0) | {"InMsec": 1500, "Kind": 1, "OutMsec": -1}


def streamed(title, artist="A", length=200, **fields) -> Track:
    return Track(f"s-{title}-{length}", title, artist, length, soundcloud=True, **fields)


def mp3(title, artist="A", length=200, **fields) -> Track:
    return Track("m", title, artist, length, path=f"C:/x/{artist} - {title}.mp3", **fields)


def test_matches_the_same_version_only():
    sources = [streamed("Believe"), streamed("Believe (DJ Bo Remix)", rating=5)]
    [result] = match([mp3("Believe (DJ Bo Remix)")], sources)
    assert [s.title for s in result.sources] == ["Believe (DJ Bo Remix)"]


@pytest.mark.parametrize(
    "target, source",
    [
        (mp3("GET OUT MY HEAD", "NOTION/Redlight"), streamed("LAMMER - Get Out My Head", "LAMMER")),
        (mp3("Call My Name", "Y U QT/Jem Cooke"), streamed("Call My Name", "Benjamin")),
        (mp3("Call My Name - Extended Mix", "Y U QT"), streamed("Call My Name", "Benjamin")),
        (mp3("She Doesn't Mind - Hardstyle", "BAKI"), streamed("she doesn't mind", "Cleopard")),
        (mp3("The Way I Are", "Timbaland/D.O.E."), streamed("the way i are", "t e s t p r e s s")),
        (mp3("Love U More", "DJ Paul Elstak"), streamed("Jim Jonathan - Love U", "Jim Jonathan")),
    ],
)
def test_same_title_by_other_people_is_not_copied(target, source):
    [result] = match([target], [source])
    assert result.sources == []


def test_uploader_may_differ_from_the_artist():
    source = streamed("Davyboi - Just Dance (Dummgeh Remix) FREE DL", "Some Label")
    [result] = match([mp3("Just Dance (Dummgeh Remix)", "Davyboi")], [source])
    assert result.sources == [source]


def test_identical_spaced_out_artist_matches():
    source = streamed("ibiza", "t e s t p r e s s")
    [result] = match([mp3("ibiza", "t e s t p r e s s")], [source])
    assert result.sources == [source]


def test_other_length_copies_stars_but_not_cues():
    source = streamed("Fine Night", length=140, rating=4, tags=["t"], cues=[CUE])
    [result] = match([mp3("Fine Night", length=200)], [source])
    change = plan(result)
    assert (change.rating, change.tags, change.cues) == (4, ["t"], [])
    assert "length differs" in change.cue_note


def test_exact_cut_wins_and_existing_values_stay():
    other = streamed("Fine Night", length=140, rating=1)
    exact = streamed("Fine Night", length=200, rating=3, tags=["a", "b"], cues=[CUE])
    [result] = match([mp3("Fine Night", rating=5, tags=["a"])], [other, exact])
    change = plan(result)
    assert (change.rating, change.tags, change.cues) == (0, ["b"], [CUE])
    assert not plan(result, with_cues=False).cues


def test_comment_block_follows_the_tags():
    names = {"a": "Peak", "b": "Vocal"}
    source = streamed("Fine Night", comment="nice /* Peak */", tags=["a"])
    [result] = match([mp3("Fine Night", tags=["b"])], [source])
    assert rekordbox.comment_for(plan(result), names) == "nice /* Peak / Vocal */"


@pytest.mark.skipif(not rb.DEFAULT_LIBRARY.is_file(), reason="no rekordbox library")
def test_copies_into_a_copy_of_your_library(tmp_path):
    for file in rb._database_files(rb.DEFAULT_LIBRARY):
        shutil.copy2(file, tmp_path)
    database = tmp_path / rb.DEFAULT_LIBRARY.name
    source = next(
        (t for t in rekordbox.read(database, "mp3").streamed if t.cues and t.tags and t.rating),
        None,
    )
    if source is None:
        pytest.skip("no streamed track with stars, tags and cues")

    # "Import" an MP3 of it into a playlist in a new folder, as rekordbox would.
    file = tmp_path / "copy.wav"
    with wave.open(str(file), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(1)
        audio.setframerate(100)
        audio.writeframes(bytes(100))
    db = rb._open(database)
    row = db.add_content(file, Title=source.title, Length=source.length)
    folder = db.create_playlist_folder("rbcopy-test-folder")
    db.add_to_playlist(db.create_playlist("rbcopy-test", parent=folder), row)
    db.commit()
    db.close()
    db.engine.dispose()

    collection = rekordbox.read(database, "rbcopy-test-folder")
    [target] = collection.targets
    [result] = match([target], [source])
    change = plan(result)
    rekordbox.write(database, [change], collection.tag_names, tmp_path / "backups", lambda: False)

    [after] = rekordbox.read(database, "rbcopy-test-folder").targets
    assert after.rating == source.rating
    assert sorted(after.tags) == sorted(source.tags)
    position = lambda cue: (cue["Kind"], cue["InMsec"], cue["OutMsec"])
    assert sorted(map(position, after.cues)) == sorted(map(position, source.cues))
    db = rb._open(database)
    summary = db.session.query(rekordbox.models.ContentCue).filter_by(ContentID=after.id).one()
    assert summary.rb_cue_count == len(source.cues) == len(json.loads(summary.Cues))
    db.close()
    db.engine.dispose()
    # a second run has nothing left to do
    [again] = match(rekordbox.read(database, "rbcopy-test-folder").targets, [source])
    assert not plan(again)
