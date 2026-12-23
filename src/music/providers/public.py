"""Public catalog and playback endpoints for Audius and Free Music Archive."""

import json
import math
import re
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from music.core.errors import AppError
from music.providers.official import ResolvedAudio, Track, cover

AUDIUS_API = "https://api.audius.co/v1/tracks"
AUDIUS_PARAMS = {"app_name": "Tingjian"}
FMA_ORIGIN = "https://freemusicarchive.org"
FMA_PAGE_SIZE = 20
MAX_METADATA = 2 * 1024 * 1024


def _metadata(url, timeout, params=None):
    with requests.get(
        url,
        params=params,
        headers={"User-Agent": "Tingjian/0.3 (+https://music-share.bot.cd/)"},
        allow_redirects=False,
        stream=True,
        timeout=timeout,
    ) as response:
        response.raise_for_status()
        if response.is_redirect:
            raise AppError("upstream_changed", "音源接口已跳转，暂不可用")
        body = bytearray()
        for chunk in response.iter_content(16384):
            body.extend(chunk)
            if len(body) > MAX_METADATA:
                raise AppError("upstream_changed", "音源的曲目信息超过大小限制")
        return bytes(body).decode("utf-8")


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value.strip()[:500] if isinstance(value, str) else ""


def _seconds(value):
    if isinstance(value, (str, int, float)):
        try:
            number = float(value)
        except ValueError:
            return 0
        return number if math.isfinite(number) and number > 0 else 0
    return 0


def _no_audio():
    return AppError("not_playable", "平台未提供公开可播放音频")


class AudiusProvider:
    def __init__(self, timeout):
        self.timeout = timeout

    def _get(self, path, **params):
        data = json.loads(_metadata(AUDIUS_API + path, self.timeout, {**AUDIUS_PARAMS, **params}))
        return _mapping(data).get("data")

    @staticmethod
    def _is_public(row):
        return (
            row.get("is_streamable") is True
            and not row.get("is_stream_gated")
            and not row.get("is_delete")
            and row.get("is_available") is not False
            and _mapping(row.get("access")).get("stream") is not False
        )

    def search_metadata(self, query, page, page_size):
        rows = self._get("/search", query=query, limit=page_size, offset=(page - 1) * page_size)
        if not isinstance(rows, list):
            raise AppError("upstream_changed", "Audius 暂未返回曲目列表")
        tracks = []
        for entry in rows[:page_size]:
            row = _mapping(entry)
            track_id, title = _text(row.get("id")), _text(row.get("title"))
            if (
                not re.fullmatch(r"[A-Za-z0-9]{1,32}", track_id)
                or not title
                or row.get("is_unlisted")
            ):
                continue
            artist = _mapping(row.get("user"))
            artwork = _mapping(row.get("artwork"))
            tracks.append(
                Track(
                    "audius",
                    track_id,
                    title,
                    _text(artist.get("name") or artist.get("handle")) or "未知歌手",
                    _text(row.get("album_name")),
                    cover(artwork.get("480x480") or artwork.get("150x150")),
                    _seconds(row.get("duration")),
                )
            )
        return tracks

    def resolve_audio(self, track_id):
        if not re.fullmatch(r"[A-Za-z0-9]{1,32}", track_id):
            raise AppError("invalid_track_id", "Audius 歌曲 ID 无效", 400)
        row = _mapping(self._get("/" + track_id))
        if row.get("id") != track_id or not self._is_public(row):
            raise _no_audio()
        return ResolvedAudio(
            f"{AUDIUS_API}/{track_id}/stream?app_name={AUDIUS_PARAMS['app_name']}",
            {},
            https_only=True,
        )

    def fetch_lyrics(self, track_id):
        from music.core.lyrics import LyricPayload

        return LyricPayload()


def _fma_url(value, prefix, suffix="/"):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    parsed = urlsplit(urljoin(FMA_ORIGIN, value))
    if (
        parsed.scheme != "https"
        or parsed.netloc != "freemusicarchive.org"
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith(prefix)
        or not parsed.path.endswith(suffix)
    ):
        return None
    parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
    if any(part in ("", ".", "..") or re.search(r"[\\/\x00-\x1f]", part) for part in parts):
        return None
    return FMA_ORIGIN + parsed.path


def _track_data(tag):
    try:
        return _mapping(json.loads(tag["data-track-info"]))
    except (KeyError, ValueError, TypeError):
        return {}


class FreeMusicArchiveProvider:
    def __init__(self, timeout):
        self.timeout = timeout

    def search_metadata(self, query, page, page_size):
        offset = (page - 1) * page_size
        first, start = divmod(offset, FMA_PAGE_SIZE)
        last = (offset + page_size - 1) // FMA_PAGE_SIZE
        entries = []
        for index in range(first, last + 1):
            html = _metadata(
                FMA_ORIGIN + "/search/",
                self.timeout,
                {"quicksearch": query, "pageSize": FMA_PAGE_SIZE, "page": index + 1},
            )
            tags = BeautifulSoup(html, "html.parser").select(".play-item[data-track-info]")
            entries.extend(tags)
            if len(tags) < FMA_PAGE_SIZE:
                break
        tracks = []
        for tag in entries[start : start + page_size]:
            row = _track_data(tag)
            track_id, title = str(row.get("id") or ""), _text(row.get("title"))
            source_page_url = _fma_url(row.get("url"), "/music/")
            if not source_page_url or not title or not re.fullmatch(r"[0-9]{1,20}", track_id):
                continue
            duration = tag.select_one("span.inline-flex.items-center")
            parts = duration.get_text(strip=True).split(":") if duration else []
            seconds = sum(_seconds(value) * 60**i for i, value in enumerate(reversed(parts)))
            album = tag.select_one(".ptxt-album a")
            image = tag.select_one("img[src]")
            tracks.append(
                Track(
                    "fma",
                    track_id,
                    title,
                    _text(row.get("artistName")) or "未知歌手",
                    _text(album.get_text(strip=True) if album else row.get("albumTitle")),
                    cover(urljoin(FMA_ORIGIN, image["src"])) if image else "",
                    seconds,
                    source_page_url,
                )
            )
        return tracks

    def resolve_audio(self, track_id, source_page_url=None):
        if not re.fullmatch(r"[0-9]{1,20}", track_id):
            raise AppError("invalid_track_id", "Free Music Archive 歌曲 ID 无效", 400)
        page = _fma_url(source_page_url, "/music/")
        if not page:
            raise _no_audio()
        html = _metadata(page, self.timeout)
        doc = BeautifulSoup(html, "html.parser")
        for tag in doc.select("[data-track-info]"):
            row = _track_data(tag)
            if str(row.get("id")) != track_id or _fma_url(row.get("url"), "/music/") != page:
                continue
            stream = _fma_url(row.get("playbackUrl"), "/track/", "/stream/")
            if stream:
                return ResolvedAudio(stream, {}, https_only=True)
        raise _no_audio()

    def fetch_lyrics(self, track_id):
        from music.core.lyrics import LyricPayload

        return LyricPayload()
