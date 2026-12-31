from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from mutagen import MutagenError
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggflac import OggFLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE
from pydantic import AnyHttpUrl, BaseModel, Field, TypeAdapter
from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.orm import load_only

from music.core.audio_probe import parse_duration
from music.core.errors import AppError
from music.db.models import Song
from music.providers import AppSource
from music.providers.matching import canonical_title, same_recording
from music.providers.official import SOURCE_NAMES, Track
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
    ".flac": ("audio/flac", [FLAC]),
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
    downloadable: bool = False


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
    playback: Literal["available", "catalog", "unavailable"]
    downloadable: bool = False


class AgentResults(BaseModel):
    items: list[AgentSong] = Field(default_factory=list)
    status: Literal["ready", "pending", "partial", "empty", "unavailable"] = "ready"
    page: Page = 1
    has_more: bool = False
    retry_after_sec: int = 0
    message: str = ""


class CatalogPage(AgentResults):
    total: int
    playable_count: int


class RecommendationFilters(BaseModel):
    scene: Preference = ""
    genre: Preference = ""
    artist: Preference = ""
    limit: Limit = 10


class AgentRecommendation(AgentResults):
    follow_up: RecommendationFilters | None = None


def manifest_version(root: Path | None) -> tuple[int, int, int] | None:
    if root is None:
        return None
    try:
        info = (root / "manifest.json").stat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_mtime_ns, info.st_size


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


def recording_key(song: Song) -> tuple[str, str]:
    verified = song.verified_track or {}
    source = verified.get("source")
    track_id = verified.get("source_track_id")
    if isinstance(source, str) and source and isinstance(track_id, str) and track_id:
        return source, track_id
    return song.source, song.source_track_id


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
        self.media_dir = media_dir
        self.media_lock = asyncio.Lock()
        self.media_version = manifest_version(media_dir)
        self._index_media(read_media(media_dir))

    def _index_media(self, files: dict[tuple[str, str], LocalAudio]) -> None:
        titles: dict[str, list[LocalAudio]] = {}
        for audio in files.values():
            if audio.entry.source == "library" and audio.duration > 0:
                titles.setdefault(canonical_title(audio.entry.title), []).append(audio)
        self.media = files
        self.library_titles = titles

    async def _refresh_media(self) -> None:
        # Publish the new index only after the whole replacement manifest is readable.
        async with self.media_lock:
            try:
                version = manifest_version(self.media_dir)
                if version == self.media_version:
                    return
                files = await asyncio.to_thread(read_media, self.media_dir)
            except (ValueError, OSError):
                logger.warning("试听清单更新失败，继续使用上次成功加载的录音")
                return
            self._index_media(files)
            self.media_version = version

    def _file(self, key: tuple[str, str]) -> LocalAudio | None:
        audio = self.media.get(key)
        if audio and audio.duration > 0 and audio.path.is_file() and not audio.path.is_symlink():
            return audio
        return None

    def _recording(self, row: Song) -> LocalAudio | None:
        # Only called with rows from the main catalog's verified query.
        audio = self._file(recording_key(row))
        if audio:
            return audio
        candidates = self.library_titles.get(canonical_title(row.title))
        if not candidates:
            return None
        original = Track(
            row.source, row.source_track_id, row.title, row.artist, duration=row.audio_duration
        )
        for candidate in candidates:
            entry = candidate.entry
            recording = Track(
                entry.source,
                entry.source_track_id,
                entry.title,
                entry.artist,
                duration=candidate.duration,
            )
            if same_recording(original, recording) and self._file(entry.key):
                return candidate
        return None

    def song(self, row: MediaEntry | Song | SongView, audio: LocalAudio | None) -> AgentSong:
        key = TrackKey(source=row.source, source_track_id=row.source_track_id)
        metadata = audio.entry if audio and audio.entry.key == key.key else row
        duration = metadata.duration
        playback = "unavailable"
        if audio:
            playback = "available"
            duration = audio.duration
        elif isinstance(row, Song):
            playback = "available"
            duration = row.audio_duration
        action = "view" if playback == "catalog" else "play"
        query = urlencode({action: "1", "s": key.source, "t": key.source_track_id})
        return AgentSong(
            **key.model_dump(),
            title=metadata.title,
            artist=metadata.artist,
            album=metadata.album,
            duration=duration,
            source_name=SOURCE_NAMES.get(key.source, "听见公开试听"),
            web_url=f"{self.origin}/?{query}",
            playback=playback,
            downloadable=bool(audio and audio.entry.downloadable),
        )

    def collect(
        self,
        rows: Iterable[MediaEntry | Song | SongView],
        *,
        include_unverified: bool = False,
        include_catalog: bool = False,
    ) -> list[AgentSong]:
        sources = set(self.service.source_names) | {"library"}
        tracks = {}
        for row in rows:
            if row.source not in sources:
                continue
            audio = self._file((row.source, row.source_track_id))
            if not audio and isinstance(row, Song):
                audio = self._recording(row)
            # Song rows come from song_query(). A metadata search or a broken
            # manifest entry alone is never evidence of a verified recording.
            verified = isinstance(row, Song)
            if not (audio or verified or include_unverified):
                continue
            try:
                song = self.song(row, audio)
            except ValueError:
                continue
            identity = recording_key(row) if isinstance(row, Song) else song.key
            if audio:
                identity = audio.entry.key
            if identity not in tracks or (audio and tracks[identity].playback != "available"):
                tracks[identity] = song
        return list(tracks.values())

    async def verified_matches(
        self,
        terms: list[str],
        *,
        source: str = "all",
        artist: str = "",
        prefer: str = "",
        include_catalog: bool = False,
    ) -> list[AgentSong]:
        await self._refresh_media()
        words = [term.split() for term in dict.fromkeys(clean(term).casefold() for term in terms)]
        rows: list[Song] = []
        if source != "library":
            query = self.service.song_query().options(
                load_only(
                    Song.source,
                    Song.source_track_id,
                    Song.title,
                    Song.artist,
                    Song.album,
                    Song.duration,
                    Song.audio_duration,
                    Song.verified_track,
                )
            )
            if source != "all":
                query = query.where(Song.source == source)
            if artist:
                query = query.where(Song.artist.icontains(artist, autoescape=True))
            if all(words):
                searchable = Song.title + " " + Song.artist + " " + Song.album
                phrases = [
                    and_(*(searchable.icontains(word, autoescape=True) for word in group))
                    for group in words
                ]
                query = query.where(or_(*phrases))
            async with self.service.db.sessions() as db:
                rows.extend(await db.scalars(query.order_by(Song.id)))

        # Keep the original matches ahead of supplemental terms and break ties by stable input order.
        ranked = []
        for row in chain(self.local_entries(source), rows):
            if artist and artist not in row.artist.casefold():
                continue
            tags = row.tags if isinstance(row, MediaEntry) else []
            text = " ".join((row.title, row.artist, row.album, *tags)).casefold()
            for index, group in enumerate(words):
                if all(word in text for word in group):
                    ranked.append((index, prefer not in text, row))
                    break
        ranked.sort(key=lambda item: item[:2])
        return self.collect((row for _, _, row in ranked), include_catalog=include_catalog)

    async def catalog_page(self, query: str, source: str, page: int) -> CatalogPage:
        songs = await self.verified_matches([query], source=source, include_catalog=True)
        total = len(songs)
        playable = sum(song.playback == "available" for song in songs)
        start = (page - 1) * 20
        items = songs[start : start + 20]
        return CatalogPage(
            items=items,
            page=page,
            status="ready" if items else "empty",
            has_more=start + 20 < total,
            total=total,
            playable_count=playable,
            message=f"曲库共 {total} 首，其中 {playable} 首可在播放器内播放",
        )

    def local_entries(self, source: str) -> Iterable[MediaEntry]:
        for audio in self.media.values():
            if source == "all" or audio.entry.source == source:
                yield audio.entry

    async def search(
        self, query: str, source: str, page: int, *, include_unverified: bool = False
    ) -> AgentResults:
        query = clean(query)
        if not query:
            raise ValueError("请输入歌曲搜索关键词")
        if not include_unverified:
            songs = await self.verified_matches([query], source=source)
            start = (page - 1) * 20
            items = songs[start : start + 20]
            return AgentResults(
                items=items,
                page=page,
                status="ready" if items else "empty",
                has_more=len(songs) > start + 20,
                message="" if items else NO_PLAYABLE_TRACKS,
            )
        await self._refresh_media()
        words = query.casefold().split()
        matches = []
        for entry in self.local_entries(source):
            text = " ".join((entry.title, entry.artist, entry.album, *entry.tags)).casefold()
            if all(word in text for word in words):
                matches.append(entry)
        if source == "library":
            start = (page - 1) * 20
            items = self.collect(matches[start : start + 20], include_unverified=True)
            return AgentResults(
                items=items,
                page=page,
                status="ready" if items else "empty",
                has_more=len(matches) > start + 20,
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
            items = self.collect(
                [*local, *(snapshot.items if snapshot else [])], include_unverified=True
            )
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
            items = self.collect(
                [*local, *(snapshot.items if snapshot else [])], include_unverified=True
            )
            return AgentResults(
                items=items,
                status="partial" if items else "unavailable",
                page=page,
                has_more=bool(snapshot and snapshot.has_more),
                retry_after_sec=5,
                message=exc.message,
            )
        items = self.collect([*local, *snapshot.items], include_unverified=True)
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

    async def recommend(
        self, filters: RecommendationFilters, extra_keywords: ExtraKeywords | None = None
    ) -> AgentRecommendation:
        artist, genre = clean(filters.artist).casefold(), clean(filters.genre)
        mood = scene_keyword(clean(filters.scene))
        terms = [genre or mood, *(extra_keywords or [])]
        songs = await self.verified_matches(terms, artist=artist, prefer=mood if genre else "")
        filtered = bool(artist or genre or mood)
        if filtered:
            items = songs[: filters.limit]
        else:
            # With no filters, every playable recording was already considered.
            items = random.sample(songs, min(len(songs), filters.limit))
        count = len(items)
        if filtered and count < filters.limit and extra_keywords is None:
            return AgentRecommendation(
                items=items,
                status="partial",
                follow_up=filters,
                message=f"首轮找到 {count} 首可播放歌曲，请提供相关关键词补选一次",
            )
        if not items:
            return AgentRecommendation(status="empty", message=NO_PLAYABLE_TRACKS)
        message = f"当前有 {count} 首符合条件的歌曲可播放" if count < filters.limit else ""
        return AgentRecommendation(items=items, message=message)

    async def lookup(self, tracks: list[TrackKey]) -> list[AgentSong]:
        await self._refresh_media()
        keys = list(dict.fromkeys(track.key for track in tracks))
        found: dict[tuple[str, str], MediaEntry | Song] = {}
        for key in keys:
            if self._file(key):
                found[key] = self.media[key].entry
        missing = [key for key in keys if key not in found and key[0] in self.service.source_names]
        if missing:
            async with self.service.db.sessions() as db:
                identity = tuple_(Song.source, Song.source_track_id)
                rows = await db.scalars(self.service.song_query().where(identity.in_(missing)))
                found.update({(row.source, row.source_track_id): row for row in rows})
        return self.collect(found[key] for key in keys if key in found)

    async def track(self, key: TrackKey) -> tuple[AgentSong | None, LocalAudio | None]:
        await self._refresh_media()
        audio = self._file(key.key)
        if audio:
            return self.song(audio.entry, audio), audio
        if key.source in self.service.source_names:
            where = (Song.source == key.source, Song.source_track_id == key.source_track_id)
            async with self.service.db.sessions() as db:
                row = await db.scalar(self.service.song_query().where(*where))
                if row:
                    audio = self._recording(row)
                    return self.song(row, audio), audio
                # Older shared links can still show the metadata of a withdrawn recording.
                row = await db.scalar(select(Song).where(*where))
                if row:
                    return self.song(SongView.model_validate(row), None), None
        previous = self.media.get(key.key)
        return (self.song(previous.entry, None) if previous else None), None

    async def live_stream(self, source: str, track_id: str):
        """Resolve the verified live playback source for a song, or None."""
        if source not in self.service.source_names or self._file((source, track_id)):
            return None
        async with self.service.db.sessions() as db:
            row = await db.scalar(
                select(Song).where(Song.source == source, Song.source_track_id == track_id)
            )
        if not row or row.verification_state != "available" or not row.verified_track:
            return None
        verified = row.verified_track
        play_source = verified.get("source")
        play_track_id = verified.get("source_track_id")
        if not isinstance(play_source, str) or not play_source:
            play_source = row.source
        if not isinstance(play_track_id, str) or not play_track_id:
            play_track_id = row.source_track_id
        if play_source not in self.service.source_names:
            return None
        page = verified.get("source_page_url")
        locator = {"source_page_url": page} if isinstance(page, str) and page else {}
        try:
            async with asyncio.timeout(self.service.settings.full_audio_verify_timeout):
                audio = await self.service.providers.resolve(play_source, play_track_id, **locator)
        except (AppError, TimeoutError):
            return None
        return play_source, audio

    async def downloadable_entries(self) -> list[MediaEntry]:
        await self._refresh_media()
        sources = set(self.service.source_names) | {"library"}
        return [
            entry
            for entry in self.local_entries("all")
            if entry.downloadable and entry.source in sources and self._file(entry.key)
        ]
