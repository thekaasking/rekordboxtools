# rbcopy

You rated, tagged and cued tracks while streaming them in rekordbox (SoundCloud, Spotify), and now
have the files. This copies that work from each streamed track to its MP3.

## Steps

1. Preview now, before importing anything:

       uv run rbcopy --files "%USERPROFILE%\Music\Downloads"

2. In rekordbox, make a playlist folder called `mp3`, put playlists in it (same names as the
   streaming ones) and import your files into them. Let rekordbox analyse them.
3. `uv run rbcopy` previews again, from rekordbox. Read the report it names.
4. Close rekordbox, then `uv run rbcopy --apply`.
5. Open rekordbox and check a few tracks, especially that cues sit on the beat.

| Flag | Does |
| --- | --- |
| `--apply` | write to rekordbox; without it nothing is changed |
| `--folder NAME` | playlist folder holding the MP3s (default `mp3`) |
| `--files DIR` | preview against files on disk (repeatable) |
| `--no-cues` | leave cue points out |

## What is copied

Stars, My Tags, colour, genre, comment and cue points. Only empty values are filled: anything you
already set on an MP3 stays, and running it twice changes nothing more.

Cue points are positions in the audio, so they are copied only when the MP3 is as long as the
streamed track (within 1 s) and has no cues yet. Even then a file from another source can be a
little offset, so check them. If rekordbox adds cues of its own during analysis, turn that off
before importing, or those tracks keep only the automatic ones.

Not copied: beatgrids, BPM, key (rekordbox analyses the file itself), play counts, and playlist
membership.

## Matching

Every streamed track in the library is considered, not only the playlist with the same name, which
only breaks ties. Titles and artists are compared as in scdownloader: a remix is not the original.
Uncertain matches get nothing and are listed in the report.

## Safety

Reading is done on a copy of `master.db`. Writing needs rekordbox closed; the database is first
copied to `%APPDATA%\RekordboxCopy\backups\`, checked afterwards, and put back if anything is
wrong. To restore by hand, see the [rbtagger notes](../rbtagger/README.md#backups-and-restoring)
(use the `RekordboxCopy` folder). As with rbtagger, not for use with Cloud Library Sync.
