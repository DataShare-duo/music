from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from mutagen import MutagenError
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggflac import OggFLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE
from pydantic import AnyHttpUrl, BaseModel, Field, TypeAdapter
from sqlalchemy import select, tuple_

from music.core.audio_probe import parse_duration
from music.core.errors import AppError
from music.db.models import Song
from music.providers import AppSource
from music.providers.official import SOURCE_NAMES
from music.schemas.api import SongList, SongView
from music.service import MusicService

Source = AppSource | Literal["library"]
SearchSource = Source | Literal["all"]
TrackID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
Keyword = Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]
Preference = Annotated[str, Field(max_length=100)]
Page = Annotated[int, Field(ge=1, le=100)]
Limit = Annotated[int, Field(ge=1, le=20)]
ExtraKeywords = Annotated[list[Keyword], Field(min_length=1, max_length=6)]
SEARCH_WAIT = 3
NO_PLAYABLE_TRACKS = "暂无符合条件且可播放的歌曲"
AUDIO_TYPES = {
    ".mp3": ("audio/mpeg", [MP3]),
    ".ogg": ("audio/ogg", [OggVorbis, OggOpus, OggFLAC]),
    ".m4a": ("audio/mp4", [MP4]),
    ".wav": ("audio/wav", [WAVE]),
}
logger = logging.getLogger(__name__)


class TrackKey(BaseModel):
    source: Source
    source_track_id: TrackID

    @property
    def key(self) -> tuple[str, str]:
        return self.source, self.source_track_id


class MediaEntry(TrackKey):
    title: Keyword
    artist: str = Field(min_length=1, max_length=200)
    album: str = Field(default="", max_length=200)
    duration: float = Field(gt=0, le=7200)
    file: str
    rights: str = Field(min_length=1, max_length=200)
    credit: str = Field(min_length=1, max_length=400)
    reference: AnyHttpUrl
    tags: list[Keyword] = Field(default_factory=list, max_length=16)


@dataclass(frozen=True)
class LocalAudio:
    entry: MediaEntry
    path: Path
    media_type: str
    duration: float


class AgentSong(TrackKey):
    title: str
    artist: str
    album: str
    duration: float = Field(ge=0)
    source_name: str
    web_url: str
    playback: Literal["available", "unavailable"]


class AgentResults(BaseModel):
    items: list[AgentSong] = Field(default_factory=list)
    status: Literal["ready", "pending", "partial", "empty", "unavailable"] = "ready"
    page: Page = 1
    has_more: bool = False
    retry_after_sec: int = 0
    message: str = ""


class RecommendationFilters(BaseModel):
    scene: Preference = ""
    genre: Preference = ""
    artist: Preference = ""
    limit: Limit = 10


class AgentRecommendation(AgentResults):
    follow_up: RecommendationFilters | None = None


def read_media(root: Path | None) -> dict[tuple[str, str], LocalAudio]:
    if root is None or not (root / "manifest.json").is_file():
        return {}
    root = root.resolve()
    entries = TypeAdapter(list[MediaEntry]).validate_json((root / "manifest.json").read_bytes())
    files = {}
    for entry in entries:
        name = Path(entry.file)
        path = (root / name).resolve()
        audio_type = AUDIO_TYPES.get(name.suffix.lower())
        if (
            str(name) != name.name
            or "/" in entry.file
            or "\\" in entry.file
            or path.parent != root
            or not path.is_file()
            or not audio_type
            or entry.key in files
        ):
            raise ValueError(f"试听清单文件无效或重复：{entry.file}")
        media_type, formats = audio_type
        try:
            duration = parse_duration(path, formats=formats)
        except (MutagenError, OSError):
            logger.warning("试听文件未通过音频格式和时长核验：%s", entry.file)
            duration = 0.0
        files[entry.key] = LocalAudio(entry, path, media_type, duration)
    return files


def clean(value: str) -> str:
    return " ".join(value.strip().split())


def scene_keyword(scene: str) -> str:
    scene = scene.casefold()
    for terms, keyword in (
        (("工作", "学习", "专注", "focus", "study"), "轻音乐"),
        (("睡前", "放松", "治愈", "sleep", "relax"), "治愈"),
        (("运动", "跑步", "健身", "workout", "run"), "运动流行"),
    ):
        if any(term in scene for term in terms):
            return keyword
    return scene


class AgentCatalog:
    def __init__(self, service: MusicService, origin: str, media_dir: Path | None):
        self.service = service
        self.origin = origin.rstrip("/")
        parts = urlsplit(self.origin)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username is not None
        ):
            raise ValueError("MUSIC_MCP_PUBLIC_ORIGIN 必须是站点来源")
        self.media = read_media(media_dir)

    def playable_audio(self, key: tuple[str, str]) -> LocalAudio | None:
        audio = self.media.get(key)
        if audio and audio.duration > 0 and audio.path.is_file():
            return audio
        return None

    def song(self, row: MediaEntry | Song | SongView) -> AgentSong:
        key = TrackKey(source=row.source, source_track_id=row.source_track_id)
        audio = self.playable_audio(key.key)
        metadata = audio.entry if audio else row
        query = urlencode({"play": "1", "s": key.source, "t": key.source_track_id})
        return AgentSong(
            **key.model_dump(),
            title=metadata.title,
            artist=metadata.artist,
            album=metadata.album,
            duration=audio.duration if audio else metadata.duration,
            source_name=SOURCE_NAMES.get(key.source, "听见公开试听"),
            web_url=f"{self.origin}/?{query}",
            playback="available" if audio else "unavailable",
        )

    def matching_media(self, query: str, source: str = "all") -> list[MediaEntry]:
        words = query.casefold().split()
        matches = []
        for audio in self.media.values():
            entry = audio.entry
            text = " ".join((entry.title, entry.artist, entry.album, *entry.tags)).casefold()
            if (source == "all" or source == entry.source) and all(word in text for word in words):
                matches.append(entry)
        return matches

    def collect(
        self, rows: list[MediaEntry | Song | SongView], *, playable_only: bool = False
    ) -> list[AgentSong]:
        sources = set(self.service.source_names) | {"library"}
        tracks = {}
        for row in rows:
            if row.source not in sources:
                continue
            try:
                song = self.song(row)
            except ValueError:
                continue
            if not playable_only or song.playback == "available":
                tracks.setdefault(song.key, song)
        return list(tracks.values())

    async def search(
        self, query: str, source: str, page: int, *, include_unverified: bool = False
    ) -> AgentResults:
        query = clean(query)
        if not query:
            raise ValueError("请输入歌曲搜索关键词")
        matches = self.matching_media(query, source)
        if not include_unverified or source == "library":
            songs = self.collect(matches, playable_only=not include_unverified)
            start = (page - 1) * 20
            items = songs[start : start + 20]
            return AgentResults(
                items=items,
                page=page,
                status="ready" if items else "empty",
                has_more=len(songs) > start + 20,
                message=NO_PLAYABLE_TRACKS if not items and not include_unverified else "",
            )
        local = matches if page == 1 else []
        snapshot: SongList | None = None
        try:
            async with asyncio.timeout(SEARCH_WAIT):
                snapshot = await self.service.search(source, query, page)
                while snapshot.refreshing:
                    await asyncio.sleep(0.25)
                    snapshot = await self.service.search(source, query, page)
        except TimeoutError:
            items = self.collect([*local, *(snapshot.items if snapshot else [])])
            return AgentResults(
                items=items,
                status="partial" if items else "pending",
                page=page,
                has_more=bool(snapshot and snapshot.has_more),
                retry_after_sec=3,
                message="还在搜索，可稍后重试",
            )
        except AppError as exc:
            if exc.status not in {429, 503}:
                raise
            items = self.collect([*local, *(snapshot.items if snapshot else [])])
            return AgentResults(
                items=items,
                status="partial" if items else "unavailable",
                page=page,
                has_more=bool(snapshot and snapshot.has_more),
                retry_after_sec=5,
                message=exc.message,
            )
        items = self.collect([*local, *snapshot.items])
        if snapshot.stale:
            status = "partial" if items else "unavailable"
        else:
            status = "ready" if items else "empty"
        return AgentResults(
            items=items,
            status=status,
            page=page,
            has_more=snapshot.has_more,
            retry_after_sec=5 if snapshot.stale else 0,
            message=snapshot.message or "",
        )

    def recommend(
        self, filters: RecommendationFilters, extra_keywords: ExtraKeywords | None = None
    ) -> AgentRecommendation:
        artist, genre = clean(filters.artist).casefold(), clean(filters.genre)
        mood = scene_keyword(clean(filters.scene))
        matches = self.matching_media(genre or mood)
        if genre and mood:
            mood_keys = {entry.key for entry in self.matching_media(mood)}
            matches.sort(key=lambda entry: entry.key in mood_keys, reverse=True)
        if extra_keywords:
            for term in dict.fromkeys(clean(keyword).casefold() for keyword in extra_keywords):
                matches.extend(self.matching_media(term))
        if artist:
            matches = [entry for entry in matches if artist in entry.artist.casefold()]
        items = self.collect(matches, playable_only=True)[: filters.limit]
        if len(items) < filters.limit and extra_keywords is None:
            return AgentRecommendation(
                items=items,
                status="partial",
                follow_up=filters,
                message=f"首轮找到 {len(items)} 首可播放的歌曲，请提供相关关键词补选一次",
            )
        if not items:
            return AgentRecommendation(status="empty", message=NO_PLAYABLE_TRACKS)
        message = f"找到 {len(items)} 首可播放的歌曲" if len(items) < filters.limit else ""
        return AgentRecommendation(items=items, message=message)

    async def lookup(
        self, tracks: list[TrackKey], *, playable_only: bool = False
    ) -> list[AgentSong]:
        keys = list(dict.fromkeys(track.key for track in tracks))
        found: dict[tuple[str, str], MediaEntry | Song] = {
            key: self.media[key].entry for key in keys if key in self.media
        }
        if playable_only:
            return self.collect(list(found.values()), playable_only=True)
        missing = [key for key in keys if key not in found and key[0] in self.service.source_names]
        if missing:
            async with self.service.db.sessions() as db:
                rows = await db.scalars(
                    select(Song).where(tuple_(Song.source, Song.source_track_id).in_(missing))
                )
                found.update({(row.source, row.source_track_id): row for row in rows})
        return self.collect([found[key] for key in keys if key in found])
