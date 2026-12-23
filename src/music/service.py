from __future__ import annotations

import asyncio
import hashlib
import logging
import math
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, select, update

from music.catalog import CatalogService, track_of
from music.core.direct_audio import DirectAudioCheck
from music.core.errors import AppError
from music.core.limits import busy
from music.core.verification import FullAudioUnavailable
from music.db.models import AudioLink, Playback, Song, SongStats, now
from music.db.time import first_time, mark_times
from music.providers import LEGACY_SOURCES
from music.providers.official import SOURCE_NAMES, Track
from music.schemas.api import NativePlaybackView, PlaybackView, SongList

logger = logging.getLogger(__name__)


class MusicService(CatalogService):
    async def _refresh_search(self, key, source, query, page, cached):
        try:
            if source == "all" or "," in source:
                selected = self.source_names if source == "all" else source.split(",")
                return await self._refresh_all_search(key, selected, query, page, cached)
            tracks = await self.providers.search(source, query, page, 20)
            ids = await self.upsert_tracks(tracks, verify=False)
            await self.set_cache(
                key, {"ids": ids, "has_more": len(tracks) == 20}, self.settings.search_ttl
            )
        except AppError as exc:
            value = dict(cached.value) if cached else {"ids": [], "has_more": False}
            value["message"], value["failed"] = exc.message, True
            await self.set_cache(key, value, self.settings.failure_cooldown)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Search metadata task failed")
            value = dict(cached.value) if cached else {"ids": []}
            value.update(message="歌曲搜索暂时失败，冷却后自动重试", failed=True)
            await self.set_cache(key, value, self.settings.failure_cooldown)

    async def _refresh_all_search(self, key, selected, query, page, cached):
        # Interleave a bounded number of results from each enabled source.
        previous = cached.value if cached else {}
        by_source = {
            source: list(previous.get("by_source", {}).get(source, [])) for source in selected
        }
        states = {
            source: {
                "source": source,
                "name": self.source_names[source],
                "status": "pending",
                "count": 0,
                "stale": bool(by_source[source]),
            }
            for source in selected
        }
        more, errors = {}, {}

        async def publish():
            async with self.locks.get("publish:" + key):
                ids = list(
                    dict.fromkeys(
                        track
                        for index in range(4)
                        for source in selected
                        for track in by_source[source][index : index + 1]
                    )
                )
                value = {
                    "ids": ids,
                    "by_source": dict(by_source),
                    "search_sources": [dict(state) for state in states.values()],
                    "has_more": any(more.values()),
                    "failed": bool(errors),
                    "stale": any(state["stale"] for state in states.values()),
                }
                if errors:
                    value["message"] = "部分音乐来源暂不可用，已展示其他来源或对应旧缓存"
                await self.set_cache(
                    key,
                    value,
                    self.settings.failure_cooldown if errors else self.settings.search_ttl,
                )

        async def one(source):
            async with self.search_source_slots:
                try:
                    tracks = await self.providers.search(source, query, page, 4)
                    ids = await self.upsert_tracks(tracks[:4], verify=False)
                    by_source[source] = ids
                    more[source] = len(tracks) >= 4
                    states[source].update(status="ok", count=len(ids), stale=False)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    errors[source] = exc.code if isinstance(exc, AppError) else "upstream_error"
                    more[source] = bool(previous.get("has_more"))
                    states[source].update(
                        status="error", count=len(by_source[source]), stale=bool(by_source[source])
                    )
                    if not isinstance(exc, AppError):
                        logger.exception("Aggregate metadata source failed: %s", source)
                await publish()

        await publish()
        async with asyncio.TaskGroup() as group:
            for source in selected:
                group.create_task(one(source))

    def search_key(self, source, query, page):
        prefix = self.catalog_key + ":" if self.restricted_sources else ""
        return "search:" + hashlib.sha256(f"{prefix}{source}:{query}:{page}".encode()).hexdigest()

    async def search(self, source, query, page):
        if source != "all":
            requested = source.split(",")
            if len(set(requested)) != len(requested) or any(
                item not in self.source_names for item in requested
            ):
                raise AppError("invalid_source", "不支持的音乐来源", 400)
            source = ",".join(item for item in self.source_names if item in requested)
        key = self.search_key(source, query, page)
        async with self.locks.get(key):
            cached = await self.cache(key)
            task = self.search_tasks.get(key)
            running = bool(task and not task.done())
            overloaded = False
            incomplete = bool(
                cached
                and not cached.value.get("failed")
                and any(
                    row.get("status") == "pending" for row in cached.value.get("search_sources", [])
                )
            )
            if not running and (not cached or cached.expires_at <= now() or incomplete):
                if len(self.search_tasks) >= self.settings.search_task_limit:
                    if not cached:
                        raise busy()
                    overloaded = True
                else:
                    self._schedule_search(key, source, query, page, cached)
                    running = True
            ids = cached.value.get("ids", []) if cached else []
            items = await self.songs(ids, verified_only=False)
            message = (
                "服务繁忙，暂时展示已有搜索结果"
                if overloaded
                else (cached.value.get("message") if cached else None)
            )
            if not message and running:
                message = "正在搜索歌曲，结果会逐步展示"
            if not message and not running and not items:
                message = "未找到匹配的歌曲"
            return SongList(
                items=items,
                count=len(items),
                search_sources=cached.value.get("search_sources", []) if cached else [],
                page=page,
                has_more=cached.value.get("has_more", False) if cached else False,
                refreshing=running,
                stale=overloaded
                or bool(
                    cached
                    and (
                        cached.expires_at <= now()
                        or cached.value.get("failed")
                        or cached.value.get("stale")
                    )
                ),
                message=message,
                updated_at=cached.updated_at if cached else None,
            )

    def _schedule_search(self, key, source, query, page, cached):
        # No await between the capacity check and task registration on this loop
        task = asyncio.create_task(
            self._refresh_search(key, source, query, page, cached), name="search-metadata"
        )
        self.search_tasks[key] = task
        task.add_done_callback(
            lambda completed: (
                self.search_tasks.pop(key, None)
                if self.search_tasks.get(key) is completed
                else None
            )
        )

    async def home(self, ids=None, *, refill=False):
        cached = await self.cache(self.catalog_key)
        items = await self.songs(home=True)
        if (not self.catalog_task or self.catalog_task.done()) and (
            not cached
            or cached.expires_at <= now()
            or (
                (refill or not items)
                and (now() - cached.updated_at).total_seconds() >= self.settings.failure_cooldown
            )
        ):
            self.catalog_task = asyncio.create_task(self.refresh_catalog(), name="catalog-refresh")
        if ids is not None:
            async with self.db.sessions() as db:
                eligible = set(
                    await db.scalars(
                        select(Song.id).where(
                            Song.id.in_(ids),
                            Song.recommended.is_(True),
                            Song.verification_state == "available",
                        )
                    )
                )
            previous = await self.songs([id_ for id_ in ids if id_ in eligible])
            seen = {song.id for song in previous}
            items = (previous + [song for song in items if song.id not in seen])[:100]
        progress = await self.progress(home=True)
        refreshing = bool(
            progress["verification_pending"] or (self.catalog_task and not self.catalog_task.done())
        )
        message = "正在验证可播放歌曲" if refreshing and not items else None
        if not items and not refreshing:
            message = (
                cached.value.get("message") if cached else None
            ) or "暂未找到可确认完整版的歌曲，系统会定期重新检查"
        return SongList(
            collection_failed=bool(
                cached
                and cached.value.get("network_failed")
                and not (self.catalog_task and not self.catalog_task.done())
            ),
            retry_after=max(3, math.ceil((cached.expires_at - now()).total_seconds()))
            if cached and not items and not refreshing
            else 3,
            items=items,
            count=len(items),
            refreshing=refreshing,
            stale=bool(cached and cached.expires_at <= now()),
            message=message,
            updated_at=cached.updated_at if cached else None,
            **progress,
        )

    async def maintain_catalog(self):
        if self.closing or (self.catalog_task and not self.catalog_task.done()):
            return
        cached = await self.cache(self.catalog_key)
        if not cached or cached.value.get("network_failed"):
            return
        if (now() - cached.updated_at).total_seconds() < self.settings.failure_cooldown:
            return
        async with self.db.sessions() as db:
            count = await db.scalar(
                select(func.count())
                .select_from(Song)
                .where(
                    Song.source.in_(self.source_names),
                    Song.recommended.is_(True),
                    Song.verification_state == "available",
                )
            )
        if (
            count < self.settings.catalog_target
            and not self.closing
            and (not self.catalog_task or self.catalog_task.done())
        ):
            self.catalog_task = asyncio.create_task(
                self.refresh_catalog(), name="catalog-background-refill"
            )

    async def refresh_catalog(self):
        async with self.locks.get(self.catalog_key):
            cached = await self.cache(self.catalog_key)
            cursor = int(cached.value.get("next_cursor", 0)) if cached else 0
            sources = [source for source in self.source_names if source in LEGACY_SOURCES] or list(
                self.source_names
            )
            keywords = self.settings.keywords
            if not keywords:
                await self.set_cache(
                    self.catalog_key,
                    {"failed": True, "message": "请配置推荐关键词"},
                    self.settings.failure_cooldown,
                )
                return
            successes, codes, count = 0, [], 0
            # Fair bounded batches, continued cursor, and cooldown prevent hot loops.
            for _ in range(10):
                async with self.db.sessions() as db:
                    pending = await db.scalar(
                        select(func.count())
                        .select_from(Song)
                        .where(
                            Song.source.in_(self.source_names),
                            Song.recommended.is_(True),
                            Song.verification_state.in_(("pending", "verifying")),
                        )
                    )
                if pending >= min(
                    self.settings.catalog_target, self.settings.verification_queue_size
                ):
                    break
                source = sources[cursor % len(sources)]
                keyword = keywords[(cursor // len(sources)) % len(keywords)]
                page = (cursor // (len(sources) * len(keywords))) % 100 + 1
                cursor += 1
                try:
                    tracks = await self.providers.search(source, keyword, page, 20)
                    ids = await self.upsert_tracks(tracks, recommended=True)
                    await self.enqueue(ids, activate=True)
                    successes += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    codes.append(exc.code if isinstance(exc, AppError) else "upstream_error")
                    if not isinstance(exc, AppError):
                        logger.exception("Recommendation source failed: %s", source)
                async with self.db.sessions() as db:
                    count = await db.scalar(
                        select(func.count())
                        .select_from(Song)
                        .where(
                            Song.source.in_(self.source_names),
                            Song.recommended.is_(True),
                            Song.verification_state == "available",
                        )
                    )
                if count >= self.settings.catalog_target:
                    break
                await asyncio.sleep(0.15)
            failed = successes == 0 and bool(codes)
            value = {
                "failed": failed,
                "network_failed": failed
                and all(code in {"upstream_timeout", "upstream_network"} for code in codes),
                "next_cursor": cursor,
            }
            if failed:
                value["message"] = "推荐音源暂不可用，系统会在冷却后继续采集"
            await self.set_cache(
                self.catalog_key,
                value,
                self.settings.catalog_ttl
                if count >= self.settings.catalog_target and not failed
                else self.settings.failure_cooldown,
            )

    def playback_view(self, pb):
        source = pb.play_source
        if pb.transport == "direct":
            return NativePlaybackView(
                id=pb.id,
                song_id=pb.song_id,
                state=pb.state,
                audio_url=pb.audio_url if pb.state in ("ready", "playing") else None,
                link_version=pb.link_version,
                refresh_count=pb.refresh_count,
                expires_at=pb.expires_at,
                play_source=source,
                play_source_name=SOURCE_NAMES.get(source),
                play_source_track_id=(pb.play_track or {}).get("source_track_id"),
                audio_duration=pb.audio_duration,
                error={"code": pb.error_code, "message": pb.error_message}
                if pb.error_code
                else None,
            )
        return PlaybackView(
            id=pb.id,
            song_id=pb.song_id,
            state=pb.state,
            stream_url=f"/api/playbacks/{pb.id}/stream?v={pb.link_version}",
            audio_kind=pb.audio_kind,
            link_version=pb.link_version,
            refresh_count=pb.refresh_count,
            expires_at=pb.expires_at,
            play_source=source,
            play_source_name=SOURCE_NAMES.get(source, source) if source else None,
            audio_duration=pb.audio_duration,
            error={"code": pb.error_code, "message": pb.error_message} if pb.error_code else None,
        )

    async def _resolve_song(self, song, preferred=None):
        original = track_of(song)
        return await self.verifier.resolve(original, preferred=preferred)

    async def _save_playback(self, pb, verified):
        direct_url = None
        if pb.transport == "direct":
            checker = getattr(self, "direct_check", None) or DirectAudioCheck(
                self.probe, self.settings.full_audio_verify_timeout
            )
            direct_url = await checker.check(verified)
        await self.save_verified(pb.song_id, verified, playback_id=pb.id)
        if direct_url:
            async with self.db.sessions() as db:
                current = await db.get(Playback, pb.id)
                current.audio_url, current.audio_headers = direct_url, {}
                await db.commit()
        return await self.get_playback(pb.id)

    async def fail_direct(self, playback_id, exc):
        """Native compatibility is not evidence that the original song is unavailable."""
        async with self.db.sessions() as db:
            current = await db.get(Playback, playback_id)
            if current and current.transport == "direct":
                current.state = "failed"
                current.error_code, current.error_message = exc.code, exc.message
                await db.commit()
        exc.playback_id = playback_id

    async def create_playback(self, song_id, request_id, transport="proxy", defer_click=False):
        async with self.locks.get(f"request:{request_id}"):
            async with self.db.sessions() as db:
                old = await db.scalar(
                    select(Playback).where(Playback.client_request_id == request_id)
                )
                if old:
                    if old.song_id != song_id or old.transport != transport:
                        raise AppError("request_conflict", "请求 ID 已用于其他歌曲", 409, old.id)
                    old = await self.get_playback(old.id)
                    if old.error_code:
                        raise AppError(
                            old.error_code,
                            old.error_message,
                            409,
                            old.id,
                            old.song_id,
                            old.error_code == "full_audio_unavailable",
                        )
                    return self.playback_view(old)
                song = await db.get(Song, song_id)
                if self.restricted_sources and song and song.source not in self.source_names:
                    raise AppError(
                        "invalid_source", "该歌曲的来源已停用", 400, song_id=song_id, hidden=True
                    )
                if not song:
                    raise AppError(
                        "full_audio_unavailable", "歌曲记录不存在，请重新搜索", 409, song_id=song_id
                    )
                pb = Playback(
                    id=str(uuid4()),
                    song_id=song_id,
                    client_request_id=request_id,
                    transport=transport,
                    click_pending=defer_click,
                    expires_at=now() + timedelta(seconds=self.settings.playback_ttl),
                    play_source=None,
                    audio_kind="full",
                )
                db.add(pb)
                if not defer_click:
                    await db.execute(
                        update(SongStats)
                        .where(SongStats.song_id == song_id)
                        .ordered_values(
                            (
                                "time_storage_mask",
                                mark_times(
                                    SongStats,
                                    "last_clicked_at",
                                    first_if_null=("first_clicked_at",),
                                ),
                            ),
                            ("click_count", SongStats.click_count + 1),
                            (
                                "first_clicked_at",
                                first_time(SongStats.first_clicked_at, now()),
                            ),
                            ("last_clicked_at", now()),
                        )
                    )
                await db.commit()
            resolving = False
            try:
                # Include time waiting for the same-song lock in the 30-second budget
                async with asyncio.timeout(self.settings.full_audio_verify_timeout):
                    async with self.locks.get(f"song:{song_id}"):
                        resolving = True
                        try:
                            preferred = (
                                Track(**song.verified_track) if song.verified_track else None
                            )
                            verified = await self._resolve_song(song, preferred=preferred)
                            pb = await self._save_playback(pb, verified)
                        except FullAudioUnavailable as exc:
                            await self.hide_song(song_id, exc)
                            await self.fail(pb.id, exc)
                            raise
            except AppError as exc:
                if transport == "direct" and not isinstance(exc, FullAudioUnavailable):
                    await self.fail_direct(pb.id, exc)
                if exc.code == "service_busy":
                    async with self.db.sessions() as db:
                        current = await db.get(Playback, pb.id)
                        current.state, current.error_code, current.error_message = (
                            "failed",
                            exc.code,
                            exc.message,
                        )
                        await db.commit()
                    exc.playback_id = pb.id
                raise
            except TimeoutError:
                if transport == "direct" and resolving:
                    exc = DirectAudioCheck.unsupported()
                    await self.fail_direct(pb.id, exc)
                    raise exc from None
                if not resolving:
                    exc = busy()
                    exc.playback_id = pb.id
                    async with self.db.sessions() as db:
                        current = await db.get(Playback, pb.id)
                        current.state, current.error_code, current.error_message = (
                            "failed",
                            exc.code,
                            exc.message,
                        )
                        await db.commit()
                    raise exc from None
                exc = FullAudioUnavailable("获取音源超时，请稍后重试", retryable=True)
                await self.hide_song(song_id, exc)
                await self.fail(pb.id, exc)
                raise exc from None
            return self.playback_view(pb)

    async def get_playback(self, playback_id, transport=None):
        async with self.db.sessions() as db:
            pb = await db.get(Playback, playback_id)
            if not pb:
                raise AppError("playback_not_found", "播放会话不存在", 404, playback_id)
            if self.restricted_sources:
                source = await db.scalar(select(Song.source).where(Song.id == pb.song_id))
                if source not in self.source_names or (
                    pb.play_source and pb.play_source not in self.source_names
                ):
                    raise AppError("invalid_source", "该播放会话的音源已停用", 410, playback_id)
            if transport and pb.transport != transport:
                raise AppError(
                    "playback_transport_mismatch", "播放会话不属于当前播放通道", 409, playback_id
                )
            if pb.expires_at <= now():
                raise AppError(
                    "playback_expired", "播放会话已过期，请重新选择歌曲", 410, playback_id
                )
            return pb

    async def fail(self, playback_id, exc):
        async with self.db.sessions() as db:
            pb = await db.get(Playback, playback_id)
            if pb:
                song_id = pb.song_id
                link = await db.get(AudioLink, pb.song_id)
                if link and link.version == pb.link_version:
                    link.last_error = exc.code
                # A terminal stream error must be distinguishable by the frontend
                if exc.code != "full_audio_unavailable":
                    exc.message = "当前完整版音频不可用，已暂时隐藏，稍后自动重新检查"
                    exc.code, exc.status = "full_audio_unavailable", 409
                pb.state, pb.error_code, pb.error_message = "failed", exc.code, exc.message
                await db.commit()
            else:
                song_id = None
        if song_id is not None and not exc.hidden:
            await self.hide_song(song_id, FullAudioUnavailable(exc.message, retryable=True))
        exc.playback_id, exc.song_id, exc.hidden = playback_id, song_id, True

    async def refresh(self, playback_id, expected_version, transport="proxy"):
        if transport == "direct":
            try:
                async with asyncio.timeout(self.settings.full_audio_verify_timeout):
                    return await self._refresh(playback_id, expected_version, transport)
            except TimeoutError:
                exc = DirectAudioCheck.unsupported()
                await self.fail_direct(playback_id, exc)
                raise exc from None
        return await self._refresh(playback_id, expected_version, transport)

    async def _refresh(self, playback_id, expected_version, transport):
        async with self.locks.get(f"playback:{playback_id}"):
            pb = await self.get_playback(playback_id, transport)
            if pb.state not in ("ready", "streaming", "playing"):
                raise AppError(
                    pb.error_code or "not_ready", pb.error_message or "播放会话尚未就绪", 409, pb.id
                )
            if pb.link_version != expected_version:
                return self.playback_view(pb)
            if pb.refresh_count >= 1:
                raise AppError(
                    "refresh_exhausted", "本次播放的刷新次数已用完，请重新点击歌曲播放", 409, pb.id
                )
            async with self.locks.get(f"song:{pb.song_id}"):
                async with self.db.sessions() as db:
                    current = await db.get(Playback, pb.id)
                    current.refresh_count += 1
                    current.state = "refreshing"
                    song = await db.get(Song, pb.song_id)
                    await db.commit()
                try:
                    preferred = Track(**pb.play_track) if pb.play_track else None
                    # During playback only refresh the chosen source, never switch sources
                    verified = await self.verifier.resolve(
                        track_of(song), preferred=preferred, only_preferred=True
                    )
                    return self.playback_view(await self._save_playback(pb, verified))
                except FullAudioUnavailable as exc:
                    await self.hide_song(song.id, exc)
                    await self.fail(pb.id, exc)
                    raise
                except AppError as exc:
                    if exc.code == "service_busy":
                        async with self.db.sessions() as db:
                            current = await db.get(Playback, pb.id)
                            current.refresh_count -= 1
                            current.state = pb.state
                            await db.commit()
                        exc.playback_id = pb.id
                    elif transport == "direct":
                        await self.fail_direct(pb.id, exc)
                    raise

    async def started(self, playback_id, transport="proxy"):
        async with self.locks.get(f"playback:{playback_id}"):
            pb = await self.get_playback(playback_id, transport)
            allowed = ("ready", "playing") if transport == "direct" else ("streaming", "playing")
            if pb.state not in allowed or (
                transport == "direct"
                and (not pb.audio_url or pb.audio_kind != "full" or pb.link_version < 1)
            ):
                raise AppError("not_streaming", "音频尚未成功传输，不能记录播放", 409, pb.id)
            if not pb.counted:
                async with self.db.sessions() as db:
                    await db.execute(
                        update(Playback)
                        .where(Playback.id == pb.id)
                        .values(counted=True, state="playing", click_pending=False)
                    )
                    values = dict(
                        listen_count=SongStats.listen_count + 1,
                        first_listened_at=first_time(SongStats.first_listened_at, now()),
                        last_listened_at=now(),
                    )
                    if pb.click_pending:
                        values.update(
                            click_count=SongStats.click_count + 1,
                            first_clicked_at=first_time(SongStats.first_clicked_at, now()),
                            last_clicked_at=now(),
                        )
                    names = ["last_listened_at"] + (["last_clicked_at"] if pb.click_pending else [])
                    first = ["first_listened_at"] + (
                        ["first_clicked_at"] if pb.click_pending else []
                    )
                    await db.execute(
                        update(SongStats)
                        .where(SongStats.song_id == pb.song_id)
                        .ordered_values(
                            (
                                "time_storage_mask",
                                mark_times(SongStats, *names, first_if_null=first),
                            ),
                            *values.items(),
                        )
                    )
                    await db.commit()
            return {"ok": True}

    async def stream_link(self, playback_id):
        async with self.locks.get(f"playback:{playback_id}"):
            pb = await self.get_playback(playback_id, "proxy")
            if pb.state in ("failed", "resolving", "refreshing"):
                raise AppError(
                    pb.error_code or "not_ready", pb.error_message or "播放链接尚未就绪", 409, pb.id
                )
            if (
                not pb.audio_url
                or pb.audio_kind != "full"
                or not pb.play_source
                or not pb.play_track
                or not pb.audio_duration
            ):
                raise AppError("missing_link", "完整版播放链接不存在", 502, pb.id)
            link = AudioLink(
                song_id=pb.song_id,
                url=pb.audio_url,
                headers=pb.audio_headers or {},
                expires_at=pb.audio_expires_at,
                version=pb.link_version,
                audio_kind="full",
                last_error=None,
            )
            return pb, link

    async def streaming(self, playback_id):
        async with self.db.sessions() as db:
            await db.execute(
                update(Playback)
                .where(Playback.id == playback_id, Playback.state.in_(["ready", "streaming"]))
                .values(state="streaming", error_code=None, error_message=None)
            )
            await db.commit()

    async def note_stream_error(self, playback_id, exc):
        async with self.db.sessions() as db:
            current = await db.get(Playback, playback_id)
            if current:
                current.error_code, current.error_message = exc.code, exc.message
                await db.commit()
