# scdownloader

Paste a SoundCloud playlist URL. For every track it:

1. checks whether you already have it (fuzzy filename match),
2. looks for a free download: SoundCloud's download button, a gate such as Hypeddit, or a link in
   the buy button or description,
3. lists the free ones you still need to grab by hand,
4. downloads an MP3 from YouTube for tracks with no free download.

## Running

    uv run scdownloader                          # REPL; 'help' lists the commands
    uv run scdownloader "<playlist url>"         # one-shot
    uv run scdownloader -n "<playlist url>"      # dry run: report only, no MP3s

For a private playlist, use its share link (the one with `/s-...`).

| Flag | Default |
| --- | --- |
| `-o`, `--output-dir` | `~/Music/Downloads` |
| `-l`, `--library` (repeatable) | `~/Music/DJ` and `~/Music/Downloads` |
| `-n`, `--dry-run` | off |
| `--show-browser` | off; use it if SoundCloud shows a captcha |
| `--refresh` | off; reload track pages instead of using the cache |

Needs Edge or Chrome, `ffmpeg` on PATH, and Node or Deno (for YouTube).

## REPL commands

Numbers are the track's position in the playlist, as shown in the link list.

| Command | Does |
| --- | --- |
| `open` / `open 10` | show the link list / open the next 10 free downloads (25 at most) |
| `have 3 7-9` | you have these |
| `missing 3` | that matched file is not this track |
| `skip 3` | not interested |
| `forget 3` | undo the three above |
| `rescan` / `refresh` | scan again / also reload every track page |

Your marks are kept in `~/.scdownloader/decisions.json` and apply to every playlist the track is
in. Track pages and checked links are cached next to it for 7 days, so a rerun is quick; the
playlist itself is always read live.

If your browser saves downloads outside the library folders (`~/Downloads`, say), move the files
in or add that folder with `-l`, or they will still count as missing.

## Output

In `<output dir>/<playlist name>/`:

- `free-downloads.html` and `.md`: free downloads to grab, tracks to check by hand, tracks still
  missing. Run it again after grabbing some and these lists shrink. At the bottom: every track
  counted as already yours with the file it matched, those with a different length first.
- `<playlist name>.m3u8`: the tracks you have, in playlist order.
- `scdownloader.log`: appended each run, every track with the folder and file it was found in.
  The same shows on screen, with a count per folder at the end.
- the downloaded MP3s.

## How it decides

**Do you have it?** Filenames in the library folders are compared word by word. A remix and the
original, or two different remixers, are not the same track. When the name is uncertain, a file of
the same length (within 2 s or 1%) that names the remixer confirms it. Otherwise it is
reported as "similar file" and no MP3 is downloaded for it, so look at those yourself.

**Is it free?** A download button or a known gate or file host counts as free. "Free download" with
no usable link, a dead link or a Bandcamp page goes to "check by hand". Links in comments are not
read.

**Which MP3?** Only a YouTube video with a matching title, version and length (within 3%) is
taken. Many SoundCloud edits are not on YouTube; those are listed with their SoundCloud link.
The files are saved at 320 kbps, but YouTube audio is only about 160 kbps to begin with, so
prefer a free download or a bought copy for anything you play out.

## Why a browser

SoundCloud's official API needs a paid Artist Pro subscription, so the tool reads the public pages
in a headless browser, about 2 seconds per track on a first scan. It accepts no cookies and does not log in. If
SoundCloud changes its pages, `soundcloud.py` is the place to fix.

## Legal disclaimer

This tool is for personal DJ practice only, mainly with remixes and dubs. Free downloads come from
the links artists publish themselves; follow whatever terms they set.

A track being a remix, or being for practice, does not by itself make downloading it legal.
Unofficial remixes may use music without permission, and downloading from YouTube is against its
terms. Check the rules where you live, and buy or get permission for anything you play in public or
share.

The software is provided as is, without warranty. The authors accept no responsibility for how it
is used or for any consequences of using it.
