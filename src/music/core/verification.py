"""Full-recording resolution without preview fallback or third-party parsers"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from music.core.errors import AppError
from music.providers.matching import duration_matches, same_recording
from music.providers.official import SOURCE_NAMES, ResolvedAudio, Track

TRANSIENT_ERRORS = {
    "upstream_timeout",
    "upstream_rate_limited",
    "upstream_error",
    "upstream_changed",
    "upstream_network",
    "probe_network_error",
    "stream_network_error",
    "verification_timeout",
}


class FullAudioUnavailable(AppError):
    def __init__(self, message="当前没有可播放的完整版音频，可以试试其他音源", retryable=False):
        super().__init__("full_audio_unavailable", message, 409, hidden=True)
        self.retryable = retryable


@dataclass
class VerifiedAudio:
    track: Track
    audio: ResolvedAudio
    duration: float


class FullAudioResolver:
    def __init__(self, providers, probe, settings, *, sources=None):
        self.providers, self.probe, self.settings = providers, probe, settings
        self.sources = sources

    async def resolve(self, original: Track, preferred: Track | None = None, only_preferred=False):
        errors = []
        attempted = set()
        selected = preferred if only_preferred and preferred else original
        selected_key = (selected.source, selected.source_track_id)
        short_audio = False
        try:
            async with asyncio.timeout(self.settings.full_audio_verify_timeout):
                deadline = (
                    asyncio.get_running_loop().time() + self.settings.full_audio_verify_timeout
                )

                async def verify(track):
                    nonlocal short_audio
                    if self.sources and track.source not in self.sources:
                        return None
                    key = (track.source, track.source_track_id)
                    if key in attempted:
                        return None
                    attempted.add(key)
                    try:
                        locator = (
                            {"source_page_url": track.source_page_url}
                            if track.source_page_url
                            else {}
                        )
                        audio = await self.providers.resolve(*key, **locator)
                        # The Soda share-page field is named audition_url, but can contain
                        # full audio during official promotions; actual bytes decide
                        if track.source != "soda" and audio.audio_kind == "preview":
                            if key == selected_key:
                                short_audio = True
                            return None
                        remaining = deadline - asyncio.get_running_loop().time()
                        if remaining <= 0:
                            raise TimeoutError
                        duration = await self.probe.duration(audio, remaining)
                        matches_track = duration_matches(duration, track.duration)
                        if matches_track and duration_matches(duration, original.duration):
                            audio.audio_kind = "full"
                            return VerifiedAudio(track, audio, duration)
                        if (
                            key == selected_key
                            and not matches_track
                            and 0 < duration < track.duration
                        ):
                            short_audio = True
                    except AppError as exc:
                        if exc.code == "service_busy":
                            raise
                        errors.append(exc.code)
                    return None

                if preferred:
                    is_original = (preferred.source, preferred.source_track_id) == (
                        original.source,
                        original.source_track_id,
                    )
                    if is_original or same_recording(original, preferred):
                        if result := await verify(preferred):
                            return result
                if not only_preferred:
                    if result := await verify(original):
                        return result
                    for source in self.settings.fallback_sources:
                        if (
                            source == original.source
                            or source not in self.providers.providers
                            or (self.sources and source not in self.sources)
                        ):
                            continue
                        try:
                            candidates = await self.providers.search(
                                source, f"{original.title} {original.artist}", 1, 20
                            )
                        except AppError as exc:
                            if exc.code == "service_busy":
                                raise
                            errors.append(exc.code)
                            continue
                        matching = [
                            track for track in candidates if same_recording(original, track)
                        ]
                        for candidate in matching[:3]:
                            if result := await verify(candidate):
                                return result
        except TimeoutError:
            raise FullAudioUnavailable("获取音源超时，请稍后重试", retryable=True) from None
        retryable = any(error in TRANSIENT_ERRORS for error in errors)
        if short_audio:
            source_name = SOURCE_NAMES.get(selected.source, selected.source)
            raise FullAudioUnavailable(
                f"{source_name}向当前服务仅返回短音频，暂时无法播放完整版",
                retryable=retryable,
            )
        if "recording_mismatch" in errors:
            raise FullAudioUnavailable("各音源暂未提供这首歌的公开完整版", retryable=retryable)
        if retryable:
            raise FullAudioUnavailable(
                "音乐平台暂时无法提供可播放的音频，请稍后重试", retryable=True
            )
        raise FullAudioUnavailable()
