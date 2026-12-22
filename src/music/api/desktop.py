"""Personal data and browser playback routes mounted only by the desktop app."""

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from music.core.errors import AppError
from music.core.lyrics import LyricsView
from music.core.restore import restore_with_timeout
from music.personal import user_key
from music.schemas.api import CreateNativePlayback, PlaybackView, RestoreSong, RestoreView

router = APIRouter(prefix="/api/desktop")
browser_playback = APIRouter()
LOCAL_PROFILE = "datashare.music.desktop"
LOCAL_USER = user_key(LOCAL_PROFILE, "local")


class PersonalAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=40)
    data: dict = Field(default_factory=dict)


class BrowserRestoreSong(RestoreSong):
    metadata_only: bool = False


@router.post("/personal")
async def personal(body: PersonalAction, request: Request):
    origin = request.headers.get("origin")
    if origin is not None and origin != str(request.base_url).rstrip("/"):
        raise AppError("cross_site_request", "不接受跨站个人操作", 403)
    return await request.app.state.personal.handle(
        body.action, body.data, LOCAL_USER, LOCAL_PROFILE
    )


@browser_playback.post("/songs/{song_id}/playbacks", response_model=PlaybackView)
async def create_playback(song_id: int, body: CreateNativePlayback, request: Request):
    return await request.app.state.service.create_playback(
        song_id, str(body.client_request_id), defer_click=body.defer_click
    )


@browser_playback.get("/playbacks/{playback_id}/lyrics", response_model=LyricsView)
async def lyrics(playback_id: str, request: Request):
    return await request.app.state.lyrics.get(playback_id, "proxy")


@browser_playback.post("/songs/restore", response_model=RestoreView)
async def restore(body: BrowserRestoreSong, request: Request):
    return await restore_with_timeout(
        request.app.state.service,
        body.source,
        body.source_track_id,
        body.query_hint,
        metadata_only=body.metadata_only,
    )


router.include_router(browser_playback)
