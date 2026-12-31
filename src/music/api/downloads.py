"""Download recordings from the media library or the live playback source."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, PositiveInt
from sqlalchemy import select

from music.agent.catalog import AgentCatalog, LocalAudio, Source, TrackID, TrackKey
from music.core.errors import AppError
from music.core.streaming import AudioStreamingResponse
from music.db.models import Song
from music.providers import HTTPS_ONLY_SOURCES
from music.providers.official import ResolvedAudio, Track

DOWNLOAD_PREFIX = "/api/song-downloads"
PAGE_SIZE = 8
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)
MEDIA_EXTENSIONS = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
}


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


def media_suffix(media_type: str) -> str:
    return MEDIA_EXTENSIONS.get(media_type.lower().strip(), ".mp3")


def no_download(message: str = "这首歌暂无可下载文件") -> AppError:
    return AppError("download_unavailable", message, 404)


def disposition(filename: str) -> str:
    return f"attachment; filename*=UTF-8''{quote(filename)}"


def download_router(service, proxy, catalog: AgentCatalog | None = None) -> APIRouter:
    router = APIRouter(prefix=DOWNLOAD_PREFIX, include_in_schema=False)

    async def local_recording(source: Source, track_id: TrackID) -> LocalAudio | None:
        if catalog is None:
            return None
        _, audio = await catalog.track(TrackKey(source=source, source_track_id=track_id))
        if audio is None or not audio.entry.downloadable:
            return None
        return audio

    async def playable_song(source: str, track_id: str) -> tuple[Song, Track] | None:
        async with service.db.sessions() as db:
            song = await db.scalar(
                select(Song).where(Song.source == source, Song.source_track_id == track_id)
            )
            if not song:
                return None
            if song.verification_state != "available" or not song.verified_track:
                return None
            verified = song.verified_track
            try:
                verified_track = Track(**verified)
            except (TypeError, ValueError):
                return None
        return song, verified_track

    async def resolve_online(verified: Track) -> ResolvedAudio:
        locator = {"source_page_url": verified.source_page_url} if verified.source_page_url else {}
        try:
            async with asyncio.timeout(service.settings.full_audio_verify_timeout):
                return await service.providers.resolve(
                    verified.source, verified.source_track_id, **locator
                )
        except TimeoutError:
            raise AppError("download_unavailable", "获取下载音源超时，请稍后重试", 504) from None

    async def online_info(verified: Track, song: Song) -> DownloadInfo:
        audio = await resolve_online(verified)
        options = {"https_only": True} if verified.source in HTTPS_ONLY_SOURCES else {}
        upstream = await proxy.open(audio.url, audio.headers, **options)
        try:
            response = upstream.response
            if response.status_code not in (200, 206):
                raise AppError(
                    "download_unavailable", f"音频服务器返回 {response.status_code}", 502
                )
            media_type = response.headers.get("content-type", "").split(";")[0].strip()
            size = int(response.headers.get("content-length", "0") or 0)
            if not media_type.startswith("audio/"):
                raise no_download("音源未返回可下载的音频文件")
            return DownloadInfo(
                file_name=download_name(song.title, song.artist, media_suffix(media_type)),
                media_type=media_type,
                size=size,
            )
        finally:
            await upstream.close()

    async def online_stream(source: str, audio: ResolvedAudio, song: Song, head: bool) -> Response:
        options = {"https_only": True} if source in HTTPS_ONLY_SOURCES else {}
        upstream = await proxy.open(audio.url, audio.headers, **options)
        response = upstream.response
        if response.status_code not in (200, 206):
            message = f"音频服务器返回 {response.status_code}"
            await upstream.close()
            raise AppError("download_unavailable", message, 502)
        media_type = response.headers.get("content-type", "").split(";")[0].strip()
        if not media_type.startswith("audio/"):
            await upstream.close()
            raise no_download("音源未返回可下载的音频文件")
        filename = download_name(song.title, song.artist, media_suffix(media_type))
        headers = {
            "Content-Type": media_type,
            "Content-Disposition": disposition(filename),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        content_length = response.headers.get("content-length")
        if content_length:
            headers["Content-Length"] = content_length
        if response.headers.get("accept-ranges"):
            headers["Accept-Ranges"] = response.headers["accept-ranges"]

        if head:
            await upstream.close()
            return Response(status_code=200, headers=headers)

        async def chunks(stream=upstream):
            try:
                async for chunk in stream.iterator:
                    yield chunk
            finally:
                await stream.close()

        return AudioStreamingResponse(chunks(), upstream=upstream, status_code=200, headers=headers)

    @router.get("", response_model=DownloadPage)
    async def recordings(page: PositiveInt = 1):
        if catalog is None:
            return DownloadPage(recordings=[], has_more=False)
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
        audio = await local_recording(source, track_id)
        if audio is not None:
            try:
                return download_info(audio)
            except FileNotFoundError:
                raise no_download() from None
        playable = await playable_song(source, track_id)
        if playable is None:
            raise no_download()
        song, verified = playable
        return await online_info(verified, song)

    @router.api_route("/{source}/{track_id}", methods=["GET", "HEAD"])
    async def download(source: Source, track_id: TrackID, request: Request):
        audio = await local_recording(source, track_id)
        if audio is not None:
            try:
                return FileResponse(
                    audio.path,
                    media_type=audio.media_type,
                    filename=download_name(
                        audio.entry.title, audio.entry.artist, audio.path.suffix
                    ),
                )
            except FileNotFoundError:
                raise no_download() from None
        playable = await playable_song(source, track_id)
        if playable is None:
            raise no_download()
        song, verified = playable
        audio = await resolve_online(verified)
        return await online_stream(verified.source, audio, song, request.method == "HEAD")

    return router
