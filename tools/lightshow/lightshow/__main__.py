import argparse
import multiprocessing as mp
import tkinter as tk

from . import visuals
from .controls import ControlPanel


def main():
    parser = argparse.ArgumentParser(description="Rekordbox light show")
    parser.add_argument("--display", type=int, default=1,
                        help="monitor index for visuals (default 1 = second)")
    parser.add_argument("--windowed", action="store_true")
    parser.add_argument("--port", type=int, default=4460, help="OSC port from rkbx_link")
    args = parser.parse_args()

    commands, events = mp.Queue(), mp.Queue()
    process = mp.Process(target=visuals.run, daemon=True,
                         args=(commands, events, args.display, args.windowed, args.port))
    process.start()
    root = tk.Tk()
    ControlPanel(root, commands, events)
    root.mainloop()
    process.join(timeout=2)


if __name__ == "__main__":
    main()
