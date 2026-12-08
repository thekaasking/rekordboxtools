"""What BetterSoundCloud is playing, from Windows' media controls."""

import asyncio
from dataclasses import dataclass

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)


@dataclass(frozen=True)
class Playing:
    title: str
    artist: str
    length: int


async def _read():
    manager = await SessionManager.request_async()
    for session in manager.get_sessions():
        if "bettersoundcloud" not in session.source_app_user_model_id.casefold():
            continue
        media = await session.try_get_media_properties_async()
        if media.title:
            length = session.get_timeline_properties().end_time.total_seconds()
            return Playing(media.title, media.artist, round(length))
    return None


def read():
    return asyncio.run(_read())
