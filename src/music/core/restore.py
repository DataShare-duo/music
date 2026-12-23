"""Restore stable platform identities without trusting client metadata."""

import asyncio

from sqlalchemy import select

from music.core.errors import AppError
from music.db.models import Song, now


async def search_metadata(service, source, hint):
    result = await service.search(source, hint, 1)
    task = service.search_tasks.get(service.search_key(source, hint, 1))
    if task:
        await asyncio.shield(task)
        result = await service.search(source, hint, 1)
    return result.items


async def restore_with_timeout(service, source, track_id, query_hint, *, metadata_only=False):
    hint = query_hint.strip()
    if not hint:
        raise AppError("invalid_query", "歌曲检索提示不能为空", 400)
    try:
        async with asyncio.timeout(service.settings.full_audio_verify_timeout):
            return await restore_song(service, source, track_id, hint, metadata_only=metadata_only)
    except TimeoutError as exc:
        raise AppError("restore_timeout", "歌曲恢复超时，请稍后重试", 504) from exc


async def restore_song(service, source, track_id, hint, *, metadata_only=False):
    if source not in service.source_names or source not in service.providers.providers:
        raise AppError("invalid_source", "不支持的音乐来源", 400)
    key = f"restore:{source}:{track_id}"
    async with service.locks.get(key):
        async with service.db.sessions() as db:
            song = await db.scalar(
                select(Song).where(Song.source == source, Song.source_track_id == track_id)
            )
        if not song:
            # The normal bounded search queue/cache is reused, never resolve audio here.
            cache_key = f"restore-miss:{source}:{track_id}"
            cached = await service.cache(cache_key)
            if cached and cached.expires_at > now():
                return {
                    "status": "unavailable",
                    "song": None,
                    "message": "当前未能恢复此平台歌曲，稍后再试",
                }
            async with asyncio.timeout(service.settings.full_audio_verify_timeout):
                await search_metadata(service, source, hint)
                async with service.db.sessions() as db:
                    song = await db.scalar(
                        select(Song).where(Song.source == source, Song.source_track_id == track_id)
                    )
            if not song:
                await service.set_cache(cache_key, {}, service.settings.failure_cooldown)
                return {
                    "status": "unavailable",
                    "song": None,
                    "message": "未找到相同平台 ID 的歌曲，不替换为其他版本",
                }
        if not metadata_only:
            await service.enqueue([song.id], activate=True)
        songs = await service.songs([song.id], verified_only=not metadata_only)
        if songs:
            return {"status": "available", "song": songs[0], "message": ""}
        if metadata_only:
            return {"status": "unavailable", "song": None, "message": "暂未找到分享的歌曲"}
        async with service.db.sessions() as db:
            song = await db.get(Song, song.id)
        pending = song.verification_state in ("pending", "verifying")
        return {
            "status": "pending" if pending else "unavailable",
            "song": None,
            "message": "正在验证可播放完整版" if pending else "歌曲暂不可播放，记录仍保留",
        }
