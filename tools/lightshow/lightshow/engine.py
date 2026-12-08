"""Pure show logic: no window, no network. Time is always passed in."""
import hashlib
import math
from collections import deque
from dataclasses import dataclass

from .settings import (COLOURS, FLASH_DUTY, FLASH_SECONDS, MAX_BAR_PCT, MAX_STROBE_HZ,
                       MIN_FLASH_INTERVAL, Settings)

# phrase -> (wave height, wave speed, glow level, beat pulse)
LOOKS = {
    "ambient": (0.50, 0.30, 0.82, 0.00),
    "intro": (0.40, 0.25, 0.74, 0.00),
    "outro": (0.35, 0.20, 0.68, 0.00),
    "verse": (0.60, 0.50, 0.80, 0.18),
    "build": (0.60, 0.60, 0.74, 0.20),
    "chorus": (1.00, 1.10, 0.90, 0.30),
    "down": (0.45, 0.18, 0.74, 0.00),
}
STALE_AFTER = 0.6  # no beat messages for this long = deck paused / no link
# strobe on builds: (until progress, flashes per beat) = 1/4, 1/8, 1/16, 1/32 notes
BUILD_RAMP = ((0.5, 1), (0.75, 2), (0.875, 4), (math.inf, 8))
MANUAL_BUILD_BEATS = 32  # manual mode: ramp over 8 bars, then hold


def classify(name: str) -> str:
    """Map rkbx_link phrase strings ('Up 2', 'Chorus 1', ...) to a look."""
    word = name.split(" ")[0].lower() if name else ""
    return {"intro": "intro", "outro": "outro", "verse": "verse", "up": "build",
            "chorus": "chorus", "down": "down", "bridge": "down"}.get(word, "ambient")


def pick_colour(artist: str, title: str, previous: str | None) -> str:
    """Stable colour per song, never the same as the previous song."""
    names = list(COLOURS)
    digest = hashlib.sha256(f"{artist}|{title}".encode()).digest()
    index = digest[0] % len(names)
    if names[index] == previous:
        index = (index + 1) % len(names)
    return names[index]


@dataclass
class Frame:
    colour: tuple
    amp: float
    phase: float
    level: float
    flash: bool
    bar: float  # height of each strobe bar, fraction of screen


class Engine:
    def __init__(self):
        self.settings = Settings()
        # live data from rkbx_link
        self.title = self.artist = ""
        self.phrase = self.next_phrase = ""
        self.countin = 0.0
        self.bpm = 120.0
        self._bar = 0.0            # position in bar, 0..4 beats
        self._bar_time = -1e9
        # colour
        self.song_colour = "Deep blue"
        self._song = ("", "")
        self._track_changed_at = None
        self._rgb = list(COLOURS[self.song_colour])
        # animation
        self._manual_beats = 0.0
        self._amp, self._speed, self._glow, self._pulse = LOOKS["ambient"]
        self._phase = 0.0
        self._last = None
        self._last_step = None
        self._flash_start = -1e9
        self._flash_length = 0.0
        self._flashes = deque(maxlen=MAX_STROBE_HZ)  # recent flash times
        self._build_length = 0.0
        self._build_start = None   # manual mode

    # ---- input -----------------------------------------------------------
    def on_osc(self, address: str, value, now: float):
        if address == "/master/beat/subdiv/4":
            self._bar, self._bar_time = float(value) * 4.0, now
        elif address == "/master/bpm/current":
            self.bpm = float(value)
        elif address in ("/master/track/title", "/master/track/artist"):
            setattr(self, address.rsplit("/", 1)[1], str(value))
            self._track_changed_at = now
        elif address == "/master/phrase/current":
            if classify(str(value)) != classify(self.phrase):
                self._build_length = 0.0
            self.phrase = str(value)
        elif address == "/master/phrase/next":
            self.next_phrase = str(value)
        elif address == "/master/phrase/countin":
            self.countin = float(value)

    def sync_downbeat(self):
        self._manual_beats = 0.0
        self._build_start = None
        self._last_step = None

    # ---- output ----------------------------------------------------------
    def playing(self, now: float) -> bool:
        return not self.settings.auto or now - self._bar_time < STALE_AFTER

    def current_look(self, now: float) -> str:
        if not self.settings.auto:
            return self.settings.manual_phrase
        return classify(self.phrase) if self.playing(now) else "ambient"

    def tick(self, now: float) -> Frame:
        s = self.settings
        dt = 0.0 if self._last is None else min(now - self._last, 0.1)
        self._last = now

        # Wait briefly so title and artist have both arrived.
        if self._track_changed_at is not None and now - self._track_changed_at > 0.25:
            song = (self.artist, self.title)
            if song != self._song:
                self._song = song
                self.song_colour = pick_colour(*song, self.song_colour)
            self._track_changed_at = None

        bpm = self.bpm if s.auto else s.manual_bpm
        playing = self.playing(now)
        offset = s.latency_ms / 1000.0 * bpm / 60.0
        if s.auto:
            since = now - self._bar_time if playing else 0.0
            beats = (self._bar + since * bpm / 60.0 + offset) % 4.0
        else:
            self._manual_beats += dt * bpm / 60.0
            beats = (self._manual_beats + offset) % 4.0
        beat_index, beat_pos = int(beats), beats % 1.0

        look = self.current_look(now)
        amp, speed, glow, pulse = LOOKS[look]
        build_flash_off = False
        if look != "build":
            self._build_start = None
        else:
            progress = 0.5
            if not s.auto:
                if self._build_start is None:
                    self._build_start = self._manual_beats
                progress = min(1.0, (self._manual_beats - self._build_start)
                               / MANUAL_BUILD_BEATS)
            elif self.countin > 0:
                self._build_length = max(self._build_length, self.countin)
                progress = 1.0 - self.countin / self._build_length
            amp += 0.4 * progress
            speed += 0.8 * progress
            glow += 0.20 * progress
        # last beat before a chorus: go dark
        if (s.auto and playing and look != "chorus" and self.countin == 1
                and classify(self.next_phrase) == "chorus"):
            build_flash_off = True

        k = 1.0 - math.exp(-dt / 0.35)
        self._amp += (amp - self._amp) * k
        self._speed += (speed - self._speed) * k
        self._glow += (glow - self._glow) * k
        self._pulse += (pulse - self._pulse) * k
        self._phase += dt * self._speed * (bpm / 120.0 if playing else 0.5)

        name = self.song_colour if s.colour == "Auto" else s.colour
        kc = 1.0 - math.exp(-dt / 0.6)
        self._rgb = [c + (t - c) * kc for c, t in zip(self._rgb, COLOURS[name])]

        if playing:
            kick = math.exp(-beat_pos * 5.0) * self._pulse
        else:
            kick = 0.0
        if look == "down":
            breathe = 0.85 + 0.15 * math.sin(now * 1.2)
        else:
            breathe = 1.0
        level = (self._glow * breathe + kick) * s.brightness

        flash = False
        if playing and not build_flash_off:
            ramp = progress if look == "build" else 0.0
            flash = self._strobe(now, look, ramp, beats, bpm)

        if build_flash_off:
            level = 0.0
        if s.blackout:
            level, flash = 0.0, False
        return Frame(tuple(self._rgb), self._amp, self._phase, level, flash,
                     max(1.0, min(s.bar_pct, MAX_BAR_PCT)) / 100.0)

    def _strobe(self, now: float, look: str, progress: float, beats: float,
                bpm: float) -> bool:
        """BPM-locked flashes: ramp up into a chorus, then groove with a fill."""
        s = self.settings
        per_beat = 0
        if s.strobe and not s.blackout and bpm > 0:
            if look == "chorus":
                per_beat = 4 if int(beats) == 3 else 1  # 1/16 burst on beat 4
            elif look == "build" and (not s.auto or classify(self.next_phrase) == "chorus"):
                per_beat = next(n for until, n in BUILD_RAMP if progress < until)
        if not per_beat:
            self._last_step = None
            return False

        max_hz = max(1.0, min(s.strobe_hz, MAX_STROBE_HZ))
        while per_beat * bpm / 60.0 > max_hz:
            per_beat /= 2  # stay on the musical grid
        position = beats * per_beat
        step = (per_beat, int(position))
        if (step != self._last_step and position % 1.0 < 0.5
                and now - self._flash_start >= MIN_FLASH_INTERVAL
                and (len(self._flashes) < MAX_STROBE_HZ or now - self._flashes[0] >= 0.99)):
            self._flash_start = now
            self._flash_length = min(FLASH_SECONDS, FLASH_DUTY * 60.0 / (bpm * per_beat))
            self._flashes.append(now)
        self._last_step = step
        return now - self._flash_start < self._flash_length
