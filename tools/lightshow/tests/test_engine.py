import pytest

from lightshow.engine import Engine, classify, pick_colour
from lightshow.settings import COLOURS


def flash_onsets(engine, seconds, feed=None, fps=120):
    onsets, was = [], False
    for i in range(int(seconds * fps)):
        t = i / fps
        if feed:
            feed(engine, t)
        on = engine.tick(t).flash
        if on and not was:
            onsets.append(t)
        was = on
    return onsets


def manual(bpm, strobe=True, phrase="chorus"):
    e = Engine()
    e.settings.manual_bpm, e.settings.strobe, e.settings.manual_phrase = bpm, strobe, phrase
    return e


@pytest.mark.parametrize("fps", (60, 144, 240))
def test_strobe_hard_limit(fps):
    for phrase in ("build", "chorus"):
        for bpm in (60, 128, 150, 175, 200, 600, 3000):
            e = manual(bpm, phrase=phrase)
            e.settings.strobe_hz = 1000
            onsets = flash_onsets(e, 25, fps=fps)
            assert onsets
            assert all(b - a >= 0.98 for a, b in zip(onsets, onsets[20:]))


def rate(onsets, start, end):
    return len([t for t in onsets if start <= t < end]) / (end - start)


def test_build_ramps_to_thirty_seconds():
    onsets = flash_onsets(manual(128, phrase="build"), 20)  # 8 bars = 15 s
    assert rate(onsets, 0, 7) == pytest.approx(128 / 60, abs=0.3)
    assert rate(onsets, 16, 20) == pytest.approx(8 * 128 / 60, abs=0.5)


def test_max_rate_setting_halves_subdivision():
    e = manual(128, phrase="build")
    e.settings.strobe_hz = 10
    assert rate(flash_onsets(e, 20), 16, 20) == pytest.approx(4 * 128 / 60, abs=0.5)


def test_ambient_brightness_is_steady():
    e = manual(124, phrase="ambient")
    assert len({round(e.tick(i / 120).level, 6) for i in range(600)}) == 1


def test_strobe_only_when_enabled_and_chorus():
    assert not flash_onsets(manual(128, strobe=False), 5)
    assert not flash_onsets(manual(128, phrase="verse"), 5)


def test_chorus_groove():
    # per bar: 3 quarter flashes + 4 sixteenths; 8 bars at 120 BPM = 16 s
    assert 55 <= len(flash_onsets(manual(120), 16)) <= 57


def test_build_strobes_only_into_chorus_and_cuts_before_it():
    e = auto_engine()

    def run(start):
        def feed(engine, t):
            engine.on_osc("/master/beat/subdiv/4", ((start + t) * 2 % 4) / 4, t)
        e._last = None
        return flash_onsets(e, 2, feed)

    e.on_osc("/master/phrase/current", "Up 1", 0)
    e.on_osc("/master/phrase/next", "Up 2", 0)
    assert not run(0)
    e.on_osc("/master/phrase/next", "Chorus 1", 0)
    e.on_osc("/master/phrase/countin", 8.0, 0)
    assert run(2)
    e.on_osc("/master/phrase/countin", 1.0, 0)
    e._flash_start = -1e9
    assert not run(4)


def auto_engine():
    e = Engine()
    e.settings.auto = e.settings.strobe = True
    return e


def test_no_strobe_when_deck_stops():
    e = auto_engine()
    e.on_osc("/master/phrase/current", "Chorus 1", 0)
    e.on_osc("/master/beat/subdiv/4", 0.0, 0)
    assert not [t for t in flash_onsets(e, 5) if t > 0.7]


def test_blackout_before_chorus_and_button():
    e = auto_engine()
    for address, value in (("/master/phrase/current", "Up 3"),
                           ("/master/phrase/next", "Chorus 1"),
                           ("/master/phrase/countin", 1.0),
                           ("/master/beat/subdiv/4", 0.9)):
        e.on_osc(address, value, 0)
    assert e.tick(0.01).level == 0
    e.on_osc("/master/phrase/countin", 8.0, 0.02)
    assert e.tick(0.03).level > 0
    e.settings.blackout = True
    assert e.tick(0.04).level == 0


def test_phrase_and_colour_mapping():
    assert [classify(x) for x in ("Up 2", "Chorus", "Bridge", "Verse 4", "")] == [
        "build", "chorus", "down", "verse", "ambient"]
    for i in range(50):
        first = pick_colour("a", str(i), None)
        assert first in COLOURS and pick_colour("a", str(i), None) == first
        assert pick_colour("a", str(i), first) != first
