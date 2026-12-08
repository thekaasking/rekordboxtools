"""Visual window (own process): pygame-ce + a single moderngl fragment shader."""
import array
import os
import queue
import sys
import time

from .engine import Engine
from .osc_input import start_listener

VERTEX = """
#version 330
in vec2 pos;
void main() { gl_Position = vec4(pos, 0.0, 1.0); }
"""

FRAGMENT = """
#version 330
uniform vec2 res;
uniform vec3 colour;
uniform float amp, phase, level, bar;
uniform bool flash, portrait;
out vec4 frag;

void main() {
    vec2 uv = gl_FragCoord.xy / res;
    vec3 hue = colour / max(max(colour.r, colour.g), max(colour.b, 0.001));
    vec3 crest = mix(hue, vec3(1.0), 0.22);
    // background: the same colour, dimmed so the waves stand out
    vec3 c = hue * 0.46 * (1.0 - 0.25 * uv.y);
    for (int i = 0; i < 4; i++) {
        float f = float(i);
        float y = 0.20 + 0.25 * f
            + amp * 0.085 * sin(uv.x * (4.5 + 1.3 * f) + phase * (1.2 + 0.35 * f) + f * 1.9)
            + amp * 0.035 * sin(uv.x * (11.0 - f) - phase * (2.0 + 0.2 * f));
        float d = uv.y - y;
        float thickness = 0.20 + 0.10 * amp;
        // crisp top edge, long fade downwards, soft glow above
        float body = smoothstep(0.012, -0.012, d) * (1.0 - smoothstep(0.0, thickness, -d));
        float glow = exp(-max(d, 0.0) * 28.0) * step(0.0, d);
        c = mix(c, hue, max(body * 0.80, glow * 0.30));
        c = mix(c, crest, exp(-abs(d) * 55.0) * 0.85);
    }
    c *= level;
    // dithering hides banding in dark gradients
    c += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0
         * step(0.001, level);
    // bars run parallel to the panel's scan lines, so each one updates at once:
    // top/bottom in landscape, left/right on a rotated (portrait) monitor
    float edge = portrait ? uv.x : uv.y;
    if (flash && (edge < bar || edge > 1.0 - bar)) c = vec3(1.0);
    frag = vec4(c, 1.0);
}
"""


def run(commands, events, display: int, windowed: bool, port: int):
    """commands: ('settings', Settings) | ('sync', None) | ('quit', None)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # true pixels on scaled displays
    os.environ["SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"] = "0"

    import moderngl
    import pygame

    server = None
    try:
        inbox: queue.Queue = queue.Queue()
        server = start_listener(port, inbox)

        pygame.display.init()
        sizes = pygame.display.get_desktop_sizes()
        if display >= len(sizes):
            display, windowed = 0, True
        size = (1280, 720) if windowed else sizes[display]
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK,
                                        pygame.GL_CONTEXT_PROFILE_CORE)
        flags = pygame.OPENGL | pygame.DOUBLEBUF | (0 if windowed else pygame.NOFRAME)
        try:
            pygame.display.set_mode(size, flags, display=display, vsync=1)
        except pygame.error:  # driver refuses vsync; clock.tick still caps the rate
            pygame.display.set_mode(size, flags, display=display)
        pygame.display.set_caption("Light show")
        pygame.mouse.set_visible(windowed)

        ctx = moderngl.create_context()
        prog = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        quad = ctx.buffer(data=array.array("f", [-1, -1, 1, -1, -1, 1, 1, 1]))
        vao = ctx.vertex_array(prog, [(quad, "2f", "pos")])

        engine = Engine()
        clock = pygame.time.Clock()
        last_status = 0.0
        running = True
        while running:
            now = time.perf_counter()
            while not commands.empty():
                kind, value = commands.get_nowait()
                if kind == "settings":
                    engine.settings = value
                elif kind == "sync":
                    engine.sync_downbeat()
                elif kind == "quit":
                    running = False
            while not inbox.empty():
                engine.on_osc(*inbox.get_nowait(), now)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_SPACE:
                        events.put(("toggle", "blackout"))
                    elif event.key == pygame.K_s:
                        events.put(("toggle", "strobe"))

            frame = engine.tick(now)
            prog["res"].value = size
            prog["colour"].value = frame.colour
            for name in ("amp", "phase", "level", "bar"):
                prog[name].value = getattr(frame, name)
            prog["flash"].value = frame.flash
            prog["portrait"].value = engine.settings.portrait
            vao.render(moderngl.TRIANGLE_STRIP)
            pygame.display.flip()
            clock.tick(240)  # upper bound if the driver ignores vsync

            if now - last_status > 0.2:
                last_status = now
                events.put(("status", {
                    "track": f"{engine.artist} - {engine.title}" if engine.title else "-",
                    "phrase": engine.phrase or "-",
                    "next": engine.next_phrase or "-",
                    "countin": engine.countin,
                    "bpm": engine.bpm,
                    "link": now - engine._bar_time < 0.6,
                    "colour": engine.song_colour,
                    "fps": clock.get_fps(),
                }))
    except Exception as exc:
        events.put(("error", f"{type(exc).__name__}: {exc}"))
        raise
    finally:
        if server:
            server.shutdown()
        pygame.quit()
        events.put(("closed", None))
