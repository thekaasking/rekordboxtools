# rekordbox tagger

A small always-on-top window showing the stars and My Tags of the song playing in
BetterSoundCloud, from your local rekordbox 7 library. Click to change them. Windows only.

## Features

- Shows title, artist, elapsed and total time of the playing song.
- Says whether the song is in your rekordbox library, and if so its BPM, key and genre.
- Sets the star rating and My Tags, and keeps the tag block in the comment in step.
- Previous, play/pause, next, and a progress bar you can click to seek.
- Holds changes while rekordbox is open and saves them later, with a backup before every save.
- Dark Windows 11-style window that stays on top.

## Quickstart

1. Install [uv](https://docs.astral.sh/uv/).
2. Double-click `start.cmd` in this folder (or `uv run rbtagger`).
3. Play a song in BetterSoundCloud that is in your rekordbox library.
4. Click stars (click the current rating to clear it) and tags.

Changes are saved a few seconds after your last click if rekordbox is closed. If it is open,
they wait, even if you close this app, and are saved the next time the app runs with rekordbox
closed.

## Do this the first time

1. With rekordbox closed, change one star and one tag on one song.
2. Wait for "Everything is saved."
3. Open rekordbox and check that song: stars, My Tag, comment. Check that your library and
   playlists look normal.

If anything is wrong, close rekordbox and this app, and restore (below).

## Backups and restoring

Before every save, `master.db` is copied to `%APPDATA%\RekordboxTagger\backups\<date-time>\`.
The newest 20 are kept, plus the first of each of the last 14 days that you saved something.

To restore, close rekordbox and this app, delete `master.db-wal` and `master.db-shm` from
`%APPDATA%\Pioneer\rekordbox` if they exist, and copy the files from a backup folder there.
This also undoes anything you did in rekordbox since that backup.

Waiting changes are in `%APPDATA%\RekordboxTagger\pending.json`. Delete it to discard them.

## What it changes

Only a track's rating, its My Tags, and the `/* tag / tag */` block at the end of its comment.
A block that does not match the track's tags is left alone. Only SoundCloud tracks already in
your library are touched.

## Limits

- Made for a library **without Cloud Library Sync**. Do not use it with sync on.
- Songs are matched by title and length (within 2 seconds), then artist. If the length differs,
  or two songs cannot be told apart, the song is shown as not in your library.
- Songs not in your library have no BPM, key or genre, and cannot be rated or tagged.
- It cannot create, rename or delete My Tags. Do that in rekordbox.
- A waiting change overwrites what you set in rekordbox for the same star or tag meanwhile.
- It cannot add songs to your library, or edit cue points or comment text.
- A rekordbox update could change the database. Try one edit again after updating.

## Wishes

Ideas, not planned work.

- Create new My Tags from the window (add only, no renaming or deleting).
- Waveform from rekordbox's analysis files, with a playhead.
- BPM for songs not in your library, by analysing the audio as it plays.

## Tests

    uv run pytest tools/rbtagger

They work on a temporary copy of your library.
