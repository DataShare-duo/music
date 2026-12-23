"""Start Web search results without accepting media URLs or writing untrusted catalog data."""

import asyncio

from fastapi import APIRouter, Request
from pydantic import ConfigDict, Field

from music.core.errors import AppError
from music.core.restore import restore_song, search_metadata
from music.providers import AppSource
from music.providers.matching import same_recording
from music.providers.official import Track
from music.schemas.api import CreatePlayback, PlaybackView

router = APIRouter(prefix="/api/web")


class SearchSelection(CreatePlayback):
    model_config = ConfigDict(extra="forbid")
    source: AppSource
    source_track_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    title: str = Field(min_length=1, max_length=500)
    artist: str = Field(min_length=1, max_length=500)
    duration: float = Field(ge=0, allow_inf_nan=False)


async def resolve_selection(service, selection):
    title = selection.title.strip()
    if not title:
        raise AppError("invalid_query", "请输入歌曲名称", 400)
    exact = await restore_song(
        service, selection.source, selection.source_track_id, title[:100], metadata_only=True
    )
    if exact["song"]:
        return exact["song"]

    # A regional catalog can omit a browser result. Only accept an official track
    # with matching artists, title, version and duration, never the first search hit.
    original = Track(
        selection.source,
        selection.source_track_id,
        title,
        selection.artist,
        duration=selection.duration,
    )
    hint = f"{title} {selection.artist}".strip()[:100]
    for source in service.settings.fallback_sources:
        if source not in service.source_names or source not in service.providers.providers:
            continue
        candidates = await search_metadata(service, source, hint)
        for candidate in candidates:
            if same_recording(original, candidate):
                return candidate
    raise AppError("recording_unavailable", "暂未找到这首歌的可播放版本", 409)


@router.post("/songs/search/playbacks", response_model=PlaybackView)
async def play_selection(body: SearchSelection, request: Request):
    service = request.app.state.service
    try:
        async with asyncio.timeout(service.settings.network_timeout):
            song = await resolve_selection(service, body)
    except TimeoutError as exc:
        raise AppError("restore_timeout", "获取歌曲信息超时，请稍后重试", 504) from exc
    return await service.create_playback(song.id, str(body.client_request_id), defer_click=True)
