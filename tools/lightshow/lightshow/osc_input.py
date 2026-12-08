"""Listen-only OSC receiver for rkbx_link. Nothing is ever sent to Rekordbox."""
import queue
import threading

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import BlockingOSCUDPServer


def start_listener(port: int, inbox: queue.Queue, host: str = "127.0.0.1"):
    def handle(address, *args):
        if args:
            inbox.put((address, args[0]))

    dispatcher = Dispatcher()
    dispatcher.set_default_handler(handle)
    server = BlockingOSCUDPServer((host, port), dispatcher)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
