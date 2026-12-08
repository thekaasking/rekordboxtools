"""What BetterSoundCloud is playing, and controlling it, through Windows' media controls."""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)


@dataclass(frozen=True)
class Playing:
    title: str
    artist: str
    length: int
    # These move all the time, so they do not make it a different song.
    position: float = field(default=0.0, compare=False)  # seconds, as of `read_at`
    paused: bool = field(default=False, compare=False)
    read_at: float = field(default=0.0, compare=False)

    def position_now(self) -> float:
        passed = 0.0 if self.paused else time.monotonic() - self.read_at
        return max(0.0, min(self.position + passed, self.length))


async def _session():
    manager = await SessionManager.request_async()
    for session in manager.get_sessions():
        if "bettersoundcloud" in session.source_app_user_model_id.casefold():
            return session
    return None


async def _read():
    session = await _session()
    if not session:
        return None
    media = await session.try_get_media_properties_async()
    if not media.title:
        return None
    timeline = session.get_timeline_properties()
    paused = session.get_playback_info().playback_status != Status.PLAYING
    position = timeline.position
    # Windows only hears the position now and then; add the time played since.
    if not paused:
        age = datetime.now(timezone.utc) - timeline.last_updated_time
        if timedelta() < age < timeline.end_time:
            position += age
    return Playing(
        media.title,
        media.artist,
        round(timeline.end_time.total_seconds()),
        position.total_seconds(),
        paused,
        time.monotonic(),
    )


async def _command(name: str, *args):
    session = await _session()
    if session:
        await getattr(session, name)(*args)


def read():
    return asyncio.run(_read())


def play_pause():
    asyncio.run(_command("try_toggle_play_pause_async"))


def previous():
    asyncio.run(_command("try_skip_previous_async"))


def next_track():
    asyncio.run(_command("try_skip_next_async"))


def seek(seconds: float):
    # Windows counts in units of 100 nanoseconds.
    asyncio.run(_command("try_change_playback_position_async", int(seconds * 10_000_000)))
