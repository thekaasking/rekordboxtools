"""The window."""

import argparse
import ctypes
import logging
import os
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import sv_ttk

from . import library, nowplaying
from .pending import Pending

DATA = Path(os.environ.get("APPDATA", Path.home())) / "RekordboxTagger"
# Wait this long after the last click, so a run of clicks is one save and one backup.
SETTLE_SECONDS = 4
# BG matches the dark theme's own background.
BG, FIELD, MUTED, ACCENT = "#1c1c1c", "#2f2f2f", "#999999", "#ff5500"


def clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02}"


def describe(track) -> str:
    """What rekordbox knows about the song. It knows nothing about ones not imported."""
    if not track:
        return "Not in your rekordbox library"
    parts = ["✓ In your rekordbox library", f"{track.bpm:g} BPM" if track.bpm else "", track.key, track.genre]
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
        self.player_problem = ""
        self.drawn = (None, None)
        self.groups = None  # the tag groups the buttons were built from

        root.title("rekordbox tagger")
        sv_ttk.set_theme("dark", root)
        style = ttk.Style(root)
        style.configure("Star.Toolbutton", font=("Segoe UI", 18), foreground=ACCENT)
        style.map("Star.Toolbutton", foreground=[("disabled", "#555555")])
        # Just the star: the theme's button background shows as boxes when disabled.
        style.layout("Star.Toolbutton", [("Toolbutton.padding", {"children": [("Toolbutton.label", {})]})])
        style.configure("Transport.Toolbutton", font=("Segoe UI Symbol", 12))
        root.configure(bg=BG, padx=12, pady=10)
        root.attributes("-topmost", True)
        self.title = self._label(font=("Segoe UI", 12, "bold"))
        self.artist = self._label(foreground=MUTED)
        self.details = self._label(foreground=MUTED)
        transport = ttk.Frame(root)
        transport.pack(fill="x", pady=2)
        self.transport = []
        for symbol, command in (
            ("⏮", nowplaying.previous),
            ("⏯", nowplaying.play_pause),
            ("⏭", nowplaying.next_track),
        ):
            button = ttk.Button(
                transport, text=symbol, style="Transport.Toolbutton",
                command=lambda c=command: self.control(c),
            )
            button.pack(side="left")
            self.transport.append(button)
        self.time = ttk.Label(transport, foreground=MUTED, width=13, anchor="e")
        self.time.pack(side="right")
        self.bar = tk.Canvas(transport, bg=BG, height=16, width=200, highlightthickness=0, cursor="hand2")
        self.bar.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.bar.create_rectangle(0, 6, 0, 10, fill=FIELD, width=0, tags="rest")
        self.bar.create_rectangle(0, 6, 0, 10, fill=ACCENT, width=0, tags="done")
        self.bar.bind("<Button-1>", self.seek)
        stars = ttk.Frame(root)
        stars.pack()
        self.stars = []
        for n in range(1, 6):
            button = ttk.Button(
                stars, text="☆", style="Star.Toolbutton", command=lambda n=n: self.rate(n)
            )
            button.pack(side="left")
            self.stars.append(button)
        self.tags_frame = ttk.Frame(root)
        self.tags_frame.pack(fill="x")
        self.tag_buttons = {}
        self.status = self._label(foreground=MUTED)

        self.wake = threading.Event()  # read the player again now, not in a second
        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.work, daemon=True).start()
        self.refresh()

    def _label(self, **options):
        # width=1 stops long text from widening the window; it wraps to the width it gets.
        label = ttk.Label(self.root, width=1, **options)
        label.pack(fill="x", pady=1)
        label.bind("<Configure>", lambda e: label.configure(wraplength=e.width))
        return label

    # Its own thread: a save must not leave the window showing the previous song, or clicks
    # would go to that one.
    def watch(self):
        while True:
            try:
                self.playing = nowplaying.read()
                self.running = library.rekordbox_running()
                self.player_problem = ""
            except Exception as error:
                self.player_problem = str(error)
            self.wake.wait(1)
            self.wake.clear()

    # Background thread for the library: reading and saving.
    def work(self):
        stamp = None
        while True:
            try:
                current = library.library_stamp(self.path)
                if current != stamp:
                    self.snapshot = library.read_snapshot(self.path)
                    stamp = current
                self.pending.prune(self.snapshot.tracks)
                changes = self.pending.copy()
                settled = time.monotonic() - self.changed_at >= SETTLE_SECONDS
                if changes and settled and not self.running and not self.error:
                    self.save(changes)
                    stamp = None
                self.problem = ""
            except Exception as error:
                self.problem = str(error)
            time.sleep(1)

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
                self.player_problem = str(error)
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
            ttk.Label(self.tags_frame, text=group.name, foreground=MUTED).pack(pady=(8, 2))
            grid = ttk.Frame(self.tags_frame)
            grid.pack()
            for i, (tag_id, name) in enumerate(group.tags):
                on = tk.BooleanVar(self.root)
                button = ttk.Checkbutton(
                    grid, text=name, variable=on, style="Toggle.TButton", width=14,
                    command=lambda t=tag_id: self.toggle(t),
                )
                button.grid(row=i // 4, column=i % 4, padx=2, pady=2, sticky="ew")
                self.tag_buttons[tag_id] = button, on

    def draw(self):
        rating, tags = self.pending.view(self.track) if self.track else (0, set())
        state = "normal" if self.track else "disabled"
        for n, button in enumerate(self.stars, 1):
            button.configure(text="★" if n <= rating else "☆", state=state)
        for tag_id, (button, on) in self.tag_buttons.items():
            on.set(tag_id in tags)
            button.configure(state=state)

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
        elif self.problem or self.player_problem:
            text = f"Problem: {self.problem or self.player_problem}"
        elif waiting and self.running:
            text = f"{waiting} track(s) waiting. Saved when you close rekordbox."
        elif waiting:
            text = "Saving…"
        else:
            text = "Everything is saved."
        self.status.configure(text=text)
        self.root.after(300, self.refresh)


def dark_title_bar(root: tk.Tk):
    root.update_idletasks()
    window = ctypes.windll.user32.GetParent(root.winfo_id())
    on = ctypes.c_int(1)
    # 20 is DWMWA_USE_IMMERSIVE_DARK_MODE
    ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 20, ctypes.byref(on), ctypes.sizeof(on))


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
    dark_title_bar(root)
    root.mainloop()


if __name__ == "__main__":
    main()
