"""Settings shared between the control panel and the visual process."""
from dataclasses import dataclass

COLOURS = {
    "Deep green": (0.00, 0.45, 0.20),
    "Deep blue": (0.04, 0.10, 0.65),
    "Deep red": (0.60, 0.02, 0.05),
    "Light blue": (0.32, 0.74, 0.95),
    "Amber": (1.00, 0.60, 0.02),
}

PHRASES = ("ambient", "verse", "build", "chorus", "down")

# Strobe safety limits. Deliberately not exposed in the UI.
MAX_STROBE_HZ = 20          # never more flashes than this in any second
MIN_FLASH_INTERVAL = 0.04   # seconds; absorbs beat-clock jitter
MAX_BAR_PCT = 10            # thickness of each bar, % of screen
FLASH_SECONDS = 0.06        # longest flash
FLASH_DUTY = 0.4            # at high rates: lit fraction of each period


@dataclass
class Settings:
    auto: bool = False
    manual_phrase: str = "ambient"
    manual_bpm: float = 124.0
    colour: str = "Auto"
    brightness: float = 1.0
    latency_ms: float = 0.0  # positive = visuals earlier
    strobe: bool = False
    strobe_hz: float = float(MAX_STROBE_HZ)  # faster subdivisions are halved
    bar_pct: float = 5.0
    portrait: bool = False  # monitor rotated: strobe bars left/right
    blackout: bool = False
