"""Download files from the configured recording library."""

import re

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel, PositiveInt

from music.agent.catalog import AgentCatalog, LocalAudio, Source, TrackID, TrackKey
from music.core.errors import AppError

DOWNLOAD_PREFIX = "/api/song-downloads"
PAGE_SIZE = 8
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)


class DownloadTrack(TrackKey):
    title: str
    artist: str


class DownloadPage(BaseModel):
    recordings: list[DownloadTrack]
    has_more: bool


class DownloadInfo(BaseModel):
    file_name: str
    media_type: str
    size: int


def download_name(title: str, artist: str, suffix: str) -> str:
    stem = " - ".join(part for part in (title.strip(), artist.strip()) if part)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", stem)[:56].strip(" .") or "听见音乐"
    if WINDOWS_DEVICE.match(stem):
        stem = "_" + stem
    return stem + suffix.lower()


def download_info(audio: LocalAudio) -> DownloadInfo:
    size = audio.path.stat().st_size
    if size <= 0:
        raise no_download()
    return DownloadInfo(
        file_name=download_name(audio.entry.title, audio.entry.artist, audio.path.suffix),
        media_type=audio.media_type,
        size=size,
    )


def no_download() -> AppError:
    return AppError("download_unavailable", "这首歌暂无可下载文件", 404)


def download_router(catalog: AgentCatalog) -> APIRouter:
    router = APIRouter(prefix=DOWNLOAD_PREFIX, include_in_schema=False)

    async def recording(source: Source, track_id: TrackID) -> LocalAudio:
        _, audio = await catalog.track(TrackKey(source=source, source_track_id=track_id))
        if audio is None or not audio.entry.downloadable:
            raise no_download()
        return audio

    @router.get("", response_model=DownloadPage)
    async def recordings(page: PositiveInt = 1):
        entries = await catalog.downloadable_entries()
        start = (page - 1) * PAGE_SIZE
        return DownloadPage(
            recordings=[
                DownloadTrack(
                    source=entry.source,
                    source_track_id=entry.source_track_id,
                    title=entry.title,
                    artist=entry.artist,
                )
                for entry in entries[start : start + PAGE_SIZE]
            ],
            has_more=len(entries) > start + PAGE_SIZE,
        )

    @router.get("/{source}/{track_id}/info", response_model=DownloadInfo)
    async def info(source: Source, track_id: TrackID):
        try:
            return download_info(await recording(source, track_id))
        except FileNotFoundError:
            raise no_download() from None

    @router.api_route("/{source}/{track_id}", methods=["GET", "HEAD"], response_class=FileResponse)
    async def download(source: Source, track_id: TrackID):
        try:
            audio = await recording(source, track_id)
            info = download_info(audio)
        except FileNotFoundError:
            raise no_download() from None
        return FileResponse(audio.path, media_type=info.media_type, filename=info.file_name)

    return router
