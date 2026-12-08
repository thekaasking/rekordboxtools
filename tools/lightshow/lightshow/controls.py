"""Tkinter control panel (main process)."""
import dataclasses
import tkinter as tk
from tkinter import ttk

from .settings import COLOURS, MAX_BAR_PCT, MAX_STROBE_HZ, PHRASES, Settings


class ControlPanel:
    def __init__(self, root: tk.Tk, commands, events):
        self.root, self.commands, self.events = root, commands, events
        d = Settings()
        types = {bool: tk.BooleanVar, str: tk.StringVar, float: tk.DoubleVar, int: tk.IntVar}
        self.vars = {f.name: types[type(getattr(d, f.name))](value=getattr(d, f.name))
                     for f in dataclasses.fields(d)}
        root.title("Light show controls")
        root.resizable(False, False)
        self._build()
        for var in self.vars.values():
            var.trace_add("write", lambda *_: self.push())
        root.bind("<space>", lambda e: self.toggle("blackout"))
        root.bind("s", lambda e: self.toggle("strobe"))
        # stop space from also "clicking" whichever widget has focus
        for cls in ("TButton", "TCheckbutton", "TRadiobutton"):
            root.unbind_class(cls, "<space>")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.push()
        self.poll()

    def _build(self):
        v = self.vars
        main = ttk.Frame(self.root, padding=12)
        main.grid()

        mode = ttk.LabelFrame(main, text="Source", padding=8)
        mode.grid(sticky="ew")
        for col, (text, value) in enumerate((("Manual", False), ("Auto (rkbx_link)", True))):
            ttk.Radiobutton(mode, text=text, variable=v["auto"], value=value).grid(
                row=0, column=col, padx=4)

        manual = ttk.LabelFrame(main, text="Manual", padding=8)
        manual.grid(sticky="ew", pady=6)
        for col, name in enumerate(PHRASES):
            ttk.Radiobutton(manual, text=name.title(), value=name, style="Toolbutton",
                            variable=v["manual_phrase"]).grid(row=0, column=col, padx=2)
        ttk.Label(manual, text="BPM").grid(row=1, column=0, pady=(6, 0))
        ttk.Spinbox(manual, from_=60, to=200, width=7, textvariable=v["manual_bpm"]).grid(
            row=1, column=1, pady=(6, 0))
        ttk.Button(manual, text="Sync downbeat",
                   command=lambda: self.commands.put(("sync", None))).grid(
            row=1, column=2, columnspan=2, pady=(6, 0))

        look = ttk.LabelFrame(main, text="Look", padding=8)
        look.grid(sticky="ew")
        rows = (("Brightness", "brightness", 0.0, 1.0),
                ("Latency (ms, + = earlier)", "latency_ms", -250, 250),
                ("Strobe bar size (% each)", "bar_pct", 1, MAX_BAR_PCT),
                ("Strobe max rate (Hz)", "strobe_hz", 3, MAX_STROBE_HZ))
        ttk.Label(look, text="Colour").grid(row=0, column=0, sticky="w")
        ttk.Combobox(look, textvariable=v["colour"], values=["Auto", *COLOURS],
                     state="readonly", width=18).grid(row=0, column=1, sticky="w")
        for row, (label, key, lo, hi) in enumerate(rows, start=1):
            ttk.Label(look, text=label).grid(row=row, column=0, sticky="w")
            ttk.Scale(look, from_=lo, to=hi, variable=v[key], length=200).grid(
                row=row, column=1)
            shown = tk.StringVar()
            fmt = "{:.2f}" if key == "brightness" else "{:.0f}"
            def show(*_, key=key, shown=shown, fmt=fmt):
                shown.set(fmt.format(float(self.vars[key].get())))
            v[key].trace_add("write", show)
            show()
            ttk.Label(look, textvariable=shown, width=5).grid(row=row, column=2)
        ttk.Checkbutton(look, text="Portrait monitor (strobe bars left/right)",
                        variable=v["portrait"]).grid(
            row=len(rows) + 1, column=0, columnspan=3, sticky="w", pady=(6, 0))

        safety = ttk.Frame(main)
        safety.grid(sticky="ew", pady=8)
        ttk.Checkbutton(safety, text="Strobe on build + chorus (S)", variable=v["strobe"]).grid(
            row=0, column=0, padx=4)
        ttk.Checkbutton(safety, text="BLACKOUT (Space)", variable=v["blackout"]).grid(
            row=0, column=1, padx=16)

        self.status = tk.StringVar(value="Starting visuals...")
        ttk.Label(main, textvariable=self.status, justify="left", wraplength=360).grid(
            sticky="w")

    def toggle(self, key):
        self.vars[key].set(not self.vars[key].get())

    def push(self):
        try:
            values = {k: var.get() for k, var in self.vars.items()}
        except tk.TclError:  # half-typed number in the BPM box
            return
        values["manual_bpm"] = min(200.0, max(60.0, values["manual_bpm"]))
        self.commands.put(("settings", Settings(**values)))

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == "toggle":
                self.toggle(value)
            elif kind == "status":
                self.status.set(
                    f"Link: {'receiving' if value['link'] else 'no beat data'}"
                    f"   BPM: {value['bpm']:.1f}   FPS: {value['fps']:.0f}\n"
                    f"Track: {value['track']}\n"
                    f"Phrase: {value['phrase']}  ->  {value['next']}"
                    f" in {value['countin']:.0f} beats\n"
                    f"Song colour: {value['colour']}")
            elif kind == "error":
                self.error = value
                self.status.set(f"Visuals failed: {value}")
            elif kind == "closed" and not getattr(self, "error", None):
                self.close()
                return
        self.root.after(50, self.poll)

    def close(self):
        self.commands.put(("quit", None))
        self.root.destroy()
