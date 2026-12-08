"""The window."""

import argparse
import ctypes
import logging
import os
import threading
import time
import tkinter as tk
from pathlib import Path

from . import library, nowplaying
from .pending import Pending

DATA = Path(os.environ.get("APPDATA", Path.home())) / "RekordboxTagger"
# Wait this long after the last click, so a run of clicks is one save and one backup.
SETTLE_SECONDS = 4
BG, FIELD, INK, MUTED, ACCENT = "#161616", "#262626", "#eeeeee", "#999999", "#ff5500"


def clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02}"


def describe(track) -> str:
    """What rekordbox knows about the song. It knows nothing about ones not imported."""
    if not track:
        return "Not in your rekordbox library"
    parts = [f"{track.bpm:g} BPM" if track.bpm else "", track.key, track.genre]
    return " · ".join(p for p in parts if p)


class App:
    def __init__(self, root: tk.Tk, library_path: Path):
        self.root = root
        self.path = library_path
        self.pending = Pending(DATA / "pending.json")
        self.snapshot = library.Snapshot([], [])
        self.playing = None
        self.track = None
        self.running = True
        self.changed_at = 0.0
        self.error = ""  # a failed save, which is not retried
        self.problem = ""  # anything else, which is
        self.drawn = (None, None)
        self.groups = None  # the tag groups the buttons were built from

        root.title("rekordbox tagger")
        root.configure(bg=BG, padx=12, pady=10)
        root.attributes("-topmost", True)
        self.title = self._label(font=("Segoe UI", 12, "bold"))
        self.artist = self._label(fg=MUTED)
        self.details = self._label(fg=MUTED)
        transport = tk.Frame(root, bg=BG)
        transport.pack(fill="x", pady=2)
        self.transport = []
        for symbol, command in (
            ("⏮", nowplaying.previous),
            ("⏯", nowplaying.play_pause),
            ("⏭", nowplaying.next_track),
        ):
            button = self._button(
                transport, symbol, lambda c=command: self.control(c), font=("Segoe UI Symbol", 12)
            )
            button.pack(side="left")
            self.transport.append(button)
        self.time = tk.Label(transport, bg=BG, fg=MUTED, width=13)
        self.time.pack(side="right")
        self.bar = tk.Canvas(transport, bg=BG, height=16, width=200, highlightthickness=0, cursor="hand2")
        self.bar.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.bar.create_rectangle(0, 6, 0, 10, fill=FIELD, width=0, tags="rest")
        self.bar.create_rectangle(0, 6, 0, 10, fill=ACCENT, width=0, tags="done")
        self.bar.bind("<Button-1>", self.seek)
        stars = tk.Frame(root, bg=BG)
        stars.pack(anchor="w")
        self.stars = []
        for n in range(1, 6):
            button = self._button(stars, "☆", lambda n=n: self.rate(n), font=("Segoe UI", 18))
            button.pack(side="left")
            self.stars.append(button)
        self.tags_frame = tk.Frame(root, bg=BG)
        self.tags_frame.pack(anchor="w", fill="x")
        self.tag_buttons = {}
        self.status = self._label(fg=MUTED)

        self.wake = threading.Event()  # read again now, not in a second
        threading.Thread(target=self.work, daemon=True).start()
        self.refresh()

    def _label(self, **options):
        options.setdefault("fg", INK)
        label = tk.Label(
            self.root, bg=BG, anchor="w", justify="left", wraplength=600, **options
        )
        label.pack(fill="x", pady=1)
        return label

    def _button(self, parent, label, command, **options):
        return tk.Button(
            parent, text=label, command=command, bg=BG, fg=INK, activebackground=FIELD,
            activeforeground=INK, disabledforeground="#555555", relief="flat", bd=0,
            **options,
        )

    # Background thread: everything slow.
    def work(self):
        stamp = None
        while True:
            try:
                self.playing = nowplaying.read()
                self.running = library.rekordbox_running()
                current = library.library_stamp(self.path)
                if current != stamp:
                    self.snapshot = library.read_snapshot(self.path)
                    stamp = current
                changes = self.pending.copy()
                settled = time.monotonic() - self.changed_at >= SETTLE_SECONDS
                if changes and settled and not self.running and not self.error:
                    self.save(changes)
                    stamp = None
                self.problem = ""
            except Exception as error:
                self.problem = str(error)
            self.wake.wait(1)
            self.wake.clear()

    def save(self, changes):
        try:
            library.apply_changes(self.path, changes, DATA / "backups")
        except library.WriteError as error:
            # rekordbox starting mid-save is not a fault: the changes simply keep waiting.
            if not library.rekordbox_running():
                self.error = str(error)
            return
        self.snapshot = library.read_snapshot(self.path)
        self.pending.done(changes)

    def control(self, command, *args):
        def send():
            try:
                command(*args)
            except Exception as error:
                self.problem = str(error)
            self.wake.set()

        threading.Thread(target=send, daemon=True).start()

    def seek(self, event):
        if self.playing and self.playing.length:
            share = max(0.0, min(event.x / self.bar.winfo_width(), 1.0))
            self.control(nowplaying.seek, share * self.playing.length)

    def draw_progress(self):
        playing = self.playing
        position = playing.position_now() if playing else 0.0
        length = playing.length if playing else 0
        width = self.bar.winfo_width()
        self.bar.coords("rest", 0, 6, width, 10)
        self.bar.coords("done", 0, 6, width * position / length if length else 0, 10)
        self.time.configure(text=f"{clock(position)} / {clock(length)}" if length else "")
        for button in self.transport:
            button.configure(state="normal" if playing else "disabled")

    def rate(self, stars: int):
        if self.track:
            rating, _ = self.pending.view(self.track)
            # Clicking the current rating clears it, as in rekordbox.
            self.pending.set_rating(self.track, 0 if rating == stars else stars)
            self.changed_at = time.monotonic()
            self.draw()

    def toggle(self, tag_id: str):
        if self.track:
            _, tags = self.pending.view(self.track)
            self.pending.set_tag(self.track, tag_id, tag_id not in tags)
            self.changed_at = time.monotonic()
            self.draw()

    def build_tags(self):
        for child in self.tags_frame.winfo_children():
            child.destroy()
        self.tag_buttons = {}
        for group in self.snapshot.groups:
            if not group.tags:
                continue
            tk.Label(self.tags_frame, text=group.name, bg=BG, fg=MUTED).pack(anchor="w", pady=(6, 0))
            grid = tk.Frame(self.tags_frame, bg=BG)
            grid.pack(anchor="w")
            for i, (tag_id, name) in enumerate(group.tags):
                button = self._button(grid, name, lambda t=tag_id: self.toggle(t), width=14)
                button.grid(row=i // 4, column=i % 4, padx=1, pady=1)
                self.tag_buttons[tag_id] = button

    def draw(self):
        rating, tags = self.pending.view(self.track) if self.track else (0, set())
        state = "normal" if self.track else "disabled"
        for n, button in enumerate(self.stars, 1):
            button.configure(text="★" if n <= rating else "☆", fg=ACCENT, state=state)
        for tag_id, button in self.tag_buttons.items():
            on = tag_id in tags
            button.configure(bg=ACCENT if on else FIELD, fg="#000000" if on else INK, state=state)

    def refresh(self):
        playing, snapshot = self.playing, self.snapshot
        self.track = playing and library.find_track(
            snapshot.tracks, playing.title, playing.artist, playing.length
        )
        waiting = len(self.pending.copy())
        # Rebuilding flashes, and the database is rewritten far more often than the tag list.
        if snapshot.groups != self.groups:
            self.groups = snapshot.groups
            self.build_tags()
        if self.drawn != (playing, snapshot):
            self.drawn = (playing, snapshot)
            self.title.configure(text=playing.title if playing else "Nothing playing")
            if not playing:
                hint = "Play a song in BetterSoundCloud."
            else:
                hint = playing.artist
            self.artist.configure(text=hint)
            self.details.configure(text=describe(self.track) if playing else "")
        self.draw()
        self.draw_progress()
        if self.error:
            text = f"Not saved: {self.error}\nYour changes are kept. Restart this app to retry."
        elif self.problem:
            text = f"Problem: {self.problem}"
        elif waiting and self.running:
            text = f"{waiting} track(s) waiting. Saved when you close rekordbox."
        elif waiting:
            text = "Saving…"
        else:
            text = "Everything is saved."
        self.status.configure(text=text)
        self.root.after(300, self.refresh)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=library.DEFAULT_LIBRARY)
    path = parser.parse_args().library
    if not path.is_file():
        raise SystemExit(f"No rekordbox database at {path}")
    logging.getLogger("pyrekordbox").setLevel(logging.ERROR)
    # One copy at a time: two would save over each other.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "RekordboxTagger")
    if ctypes.get_last_error() == 183:  # already exists
        raise SystemExit("rekordbox tagger is already open")
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp on scaled displays
    root = tk.Tk()
    App(root, path)
    root.mainloop()


if __name__ == "__main__":
    main()
