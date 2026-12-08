# lightshow

Waves in one colour per song, with optional strobe bars on builds and choruses.

```sh
uv run lightshow                 # visuals fullscreen on monitor 2
uv run lightshow --windowed
uv run lightshow --display 0     # other monitor index
uv run pytest tools/lightshow
```

Starts in Manual mode. Keys (either window): `Space` blackout, `S` strobe. `Esc` in the visual window quits.

## rkbx_link

Put [rkbx_link](https://github.com/grufkork/rkbx_link/releases/latest) in `rkbx_link/` in this folder
(not tracked by git). In its `config` file (keep your licence key):

```
keeper.rekordbox_version 7.2.20
keeper.decks 2
osc.enabled true
osc.destination 127.0.0.1:4460
osc.phrase_output_format string
osc.msg.master/phrase true
osc.msg.master/beat/subdiv 4
```

Enable phrase analysis in Rekordbox, start `lightshow`, then `rkbx_link.exe`, then load a track.
Track and phrase are only sent when they change, so if you restart the app, restart rkbx_link too.

## Strobe

Off by default. White bars at the top and bottom (default 5% of the screen each, max 10%),
locked to the BPM.

On a rotated monitor, set Windows display orientation to Portrait and tick "Portrait monitor".
The bars move to the left and right edges, parallel to the panel's scan lines, so each bar
updates at once instead of sweeping along its length.

| Phrase | Pattern |
|---|---|
| Build before a chorus | 1/4 -> 1/8 -> 1/16 -> 1/32 notes, black on the last beat |
| Chorus | 1/4 notes on beats 1-3, 1/16 burst on beat 4 |

At 128 BPM, 1/32 is about 17 Hz. Subdivisions faster than the max rate slider are halved.
Hard limit: 20 flashes per second. In manual mode the build ramps over 8 bars, then holds.

**Warning:** rates around 15-20 Hz are the most likely to trigger photosensitive seizures.
Lower the max rate to 3 Hz if anyone sensitive may see the screen.

## Files

| File | Role |
|---|---|
| `settings.py` | colours, limits, UI settings |
| `engine.py` | phrase looks, song colour, beat clock, strobe gate |
| `osc_input.py` | listen-only OSC receiver |
| `visuals.py` | visual process and shader |
| `controls.py` | Tkinter panel |
