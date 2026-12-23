"""Metadata-only adapters for the pinned musicdl commit

Never invoke musicdl.search(), download(), or any third-party parser
Only request-protocol helpers and the official Soda share-page parser are reused
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from functools import cache, partial
from html import unescape
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urljoin, urlsplit

import requests

from music.core.errors import AppError
from music.core.limits import BoundedExecutor
from music.providers import LEGACY_SOURCES

SOURCE_NAMES = {
    "soda": "汽水音乐",
    "qq": "QQ音乐",
    "kugou": "酷狗音乐",
    "netease": "网易云音乐",
    "kuwo": "酷我音乐",
    "audius": "Audius",
    "fma": "Free Music Archive",
}
UPSTREAM_COMMIT = "dca2f0967e46a8faf8d279737535471102d74ca3"


@cache
def _musicdl_sources():
    # musicdl imports all providers in this package's initializer. Import the
    # parent first so concurrent cold requests do not each hold a child lock.
    return importlib.import_module("musicdl.modules.sources")


@dataclass
class Track:
    source: str
    source_track_id: str
    title: str
    artist: str = "未知歌手"
    album: str = ""
    cover_url: str = ""
    duration: float = 0
    source_page_url: str | None = None


@dataclass
class ResolvedAudio:
    url: str
    headers: dict[str, str]
    audio_kind: Literal["preview", "full", "unknown"] = "unknown"
    expires_at: datetime | None = None
    https_only: bool = False


def cover(value) -> str:
    if isinstance(value, str):
        if not value.startswith(("https://", "http://")):
            return ""
        host = urlsplit(value).hostname or ""
        if host.endswith(".douyinpic.com") and "~" not in value and not urlsplit(value).query:
            return value + "~c5_500x500.jpg"
        return value
    if isinstance(value, dict):
        urls = value.get("urls") or []
        if urls:
            base = urls[0]
            uri = value.get("uri") or ""
            return cover(base + uri if not base.rstrip("/").endswith(uri) else base)
    return ""


def artists(values) -> str:
    return (
        ", ".join(str(a.get("name", "")) for a in (values or []) if isinstance(a, dict))
        or "未知歌手"
    )


class OfficialProvider:
    def __init__(self, source: str, timeout: float):
        self.source, self.timeout = source, timeout

    def _client_class(self):
        return getattr(
            _musicdl_sources(),
            {
                "soda": "SodaMusicClient",
                "qq": "QQMusicClient",
                "kugou": "KugouMusicClient",
                "netease": "NeteaseMusicClient",
                "kuwo": "KuwoMusicClient",
            }[self.source],
        )

    def _session(self):
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0",
                "Referer": {
                    "soda": "https://music.douyin.com/",
                    "netease": "https://music.163.com/",
                    "qq": "https://y.qq.com/",
                    "kugou": "https://www.kugou.com/",
                    "kuwo": "https://www.kuwo.cn/",
                }[self.source],
            }
        )
        return session

    def search_metadata(self, query: str, page: int, page_size: int) -> list[Track]:
        cls = self._client_class()
        client = None
        if self.source in {"qq", "kugou"}:
            client = cls(
                search_size_per_source=page * page_size,
                search_size_per_page=page_size,
                disable_print=True,
            )
            spec = client._constructsearchurls(query)[page - 1]
        else:
            ctx = SimpleNamespace(
                search_size_per_source=page * page_size, search_size_per_page=page_size
            )
            spec = cls._constructsearchurls(ctx, query)[page - 1]
        with self._session() as session:
            if client:
                session.headers.update(client.default_search_headers)
            if isinstance(spec, dict):
                response = session.post(
                    spec["url"],
                    data=spec.get("data"),
                    params=spec.get("params"),
                    timeout=self.timeout,
                )
            elif self.source == "netease":
                response = session.post(spec["url"], data=spec["data"], timeout=self.timeout)
            else:
                response = session.get(spec.replace("http://", "https://", 1), timeout=self.timeout)
            response.raise_for_status()
            if not response.content:
                log_id = re.sub(r"[^A-Za-z0-9_-]", "", response.headers.get("x-tt-logid", ""))[:80]
                suffix = f"，上游请求 ID：{log_id}" if log_id and self.source == "soda" else ""
                raise AppError(
                    "upstream_empty_response",
                    f"{SOURCE_NAMES[self.source]}搜索接口返回空响应，请稍后重试" + suffix,
                    502,
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise AppError(
                    "upstream_invalid_response",
                    f"{SOURCE_NAMES[self.source]}搜索接口返回了无效数据，请稍后重试",
                    502,
                ) from exc
        if self.source == "soda":
            if "result_groups" not in data:
                raise AppError("upstream_changed", "汽水搜索接口受限或返回结构发生变化")
            groups = data["result_groups"] or []
            rows = groups[0].get("data", []) if groups else []
            tracks = []
            for row in rows:
                track = (row.get("entity") or {}).get("track") or (
                    (row.get("entity") or {}).get("track_wrapper") or {}
                ).get("track")
                if not track or not track.get("id") or not track.get("name"):
                    continue
                album = track.get("album") or {}
                tracks.append(
                    Track(
                        "soda",
                        str(track["id"]),
                        track["name"],
                        artists(track.get("artists")),
                        album.get("name", ""),
                        cover(album.get("url_cover")),
                        float(track.get("duration") or 0) / 1000,
                    )
                )
            return tracks
        if self.source == "qq":
            rows = (
                (
                    (data.get("music.search.SearchCgiService.DoSearchForQQMusicMobile") or {}).get(
                        "data"
                    )
                    or {}
                )
                .get("body", {})
                .get("item_song", [])
            )
            return [
                Track(
                    "qq",
                    str(row.get("mid") or row.get("songmid")),
                    row.get("title") or row.get("name") or "",
                    ", ".join(
                        x.get("name", "") for x in row.get("singer", []) if isinstance(x, dict)
                    ),
                    (row.get("album") or {}).get("name", ""),
                    cover(
                        f"https://y.gtimg.cn/music/photo_new/T002R800x800M000{(row.get('album') or {}).get('mid', '')}.jpg"
                    ),
                    float(row.get("interval") or 0),
                )
                for row in rows
                if row.get("mid") or row.get("songmid")
            ]
        if self.source == "kugou":
            rows = (data.get("data") or {}).get("lists", [])
            return [
                Track(
                    "kugou",
                    str(row.get("FileHash") or row.get("HQFileHash") or row.get("Hash") or ""),
                    unescape(row.get("SongName") or row.get("OriSongName") or ""),
                    unescape(row.get("SingerName") or "未知歌手"),
                    unescape(row.get("AlbumName") or ""),
                    cover(
                        (row.get("trans_param") or {})
                        .get("union_cover", "")
                        .replace("{size}", "300")
                    ),
                    float(row.get("Duration") or row.get("ResDuration") or 0),
                )
                for row in rows
                if row.get("FileHash") or row.get("HQFileHash") or row.get("Hash")
            ]
        if self.source == "netease":
            if data.get("code") != 200:
                raise AppError("access_denied", "网易云搜索接口当前不可用或需要授权")
            return [
                Track(
                    "netease",
                    str(t["id"]),
                    t["name"],
                    artists(t.get("ar") or t.get("artists")),
                    (t.get("al") or t.get("album") or {}).get("name", ""),
                    cover((t.get("al") or t.get("album") or {}).get("picUrl")),
                    float(t.get("dt") or t.get("duration") or 0) / 1000,
                )
                for t in data.get("result", {}).get("songs", [])
            ]
        if "abslist" not in data:
            raise AppError("upstream_changed", "酷我搜索接口受限或返回结构发生变化")
        return [
            Track(
                "kuwo",
                str(t.get("MUSICRID") or t.get("musicrid") or "").removeprefix("MUSIC_"),
                unescape(t.get("SONGNAME") or t.get("name") or ""),
                unescape(t.get("ARTIST") or "未知歌手"),
                unescape(t.get("ALBUM") or ""),
                cover(t.get("hts_MVPIC") or t.get("albumpic")),
                float(t.get("DURATION") or 0),
            )
            for t in data["abslist"]
            if t.get("MUSICRID") or t.get("musicrid")
        ]

    def _lyric_request(self, session, method, url, **kwargs):
        # Only fixed official endpoints, no arbitrary URL or unchecked redirects
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in {
            "music.douyin.com",
            "interface3.music.163.com",
            "m.kuwo.cn",
        }:
            raise AppError("invalid_lyric_url", "歌词请求地址无效")
        with session.request(
            method, url, timeout=self.timeout, stream=True, allow_redirects=False, **kwargs
        ) as response:
            response.raise_for_status()
            if response.is_redirect:
                raise AppError("lyrics_redirect", "歌词接口发生跳转，暂不可用")
            chunks, size = [], 0
            for chunk in response.iter_content(8192):
                size += len(chunk)
                if size > 2 * 1024 * 1024:
                    raise AppError("lyrics_too_large", "歌词接口响应过大")
                chunks.append(chunk)
            response._content = b"".join(chunks)
            response._content_consumed = True
            if not response.encoding:
                response.encoding = "utf-8"
            return response

    def fetch_lyrics(self, track_id: str):
        from music.core.lyrics import LyricPayload

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", track_id):
            raise AppError("invalid_track_id", "平台歌曲 ID 无效", 400)
        with self._session() as session:
            if self.source == "soda":
                context = SimpleNamespace(
                    get=lambda url, **kwargs: self._lyric_request(session, "GET", url, **kwargs)
                )
                data = self._client_class()._getsongmetainfo(context, track_id)
                return LyricPayload(text=str(data.get("lyric") or ""))
            if self.source == "netease":
                response = self._lyric_request(
                    session,
                    "POST",
                    "https://interface3.music.163.com/api/song/lyric",
                    data={
                        "id": track_id,
                        "cp": "false",
                        "tv": "0",
                        "lv": "0",
                        "rv": "0",
                        "kv": "0",
                        "yv": "0",
                        "ytv": "0",
                        "yrv": "0",
                    },
                )
                data = response.json()
                if data.get("code") != 200:
                    raise AppError("lyrics_unavailable", "歌词接口当前不可用")
                return LyricPayload(
                    text=str((data.get("lrc") or {}).get("lyric") or ""),
                    instrumental=data.get("nolyric") is True,
                )
            response = self._lyric_request(
                session,
                "GET",
                "https://m.kuwo.cn/newh5/singles/songinfoandlrc",
                params={"musicId": track_id},
            )
            data = response.json().get("data")
            if not isinstance(data, dict):
                raise AppError("lyrics_unavailable", "歌词接口当前不可用")
            rows = data.get("lrclist") or []
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise AppError("lyrics_unavailable", "歌词格式无效")
            return LyricPayload(rows=rows)

    def resolve_audio(self, track_id: str) -> ResolvedAudio:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", track_id):
            raise AppError("invalid_track_id", "平台歌曲 ID 无效", 400)
        if self.source in {"qq", "netease", "kuwo"}:
            _musicdl_sources()
        with self._session() as session:
            if self.source == "soda":
                # Calling this isolated parser never enters the third-party/full-track paths
                ctx = SimpleNamespace(get=partial(session.get, timeout=self.timeout))
                metadata = self._client_class()._getsongmetainfo(ctx, track_id)
                url = metadata.get("audition_url")
                kind = "preview"
            elif self.source == "qq":
                from musicdl.modules.sources.qq import QQMusicClientUtils, SongFileType

                url = None
                for quality in SongFileType.SORTED_QUALITIES.value:
                    params = {
                        "filename": [f"{quality[0]}{track_id}{track_id}{quality[1]}"],
                        "guid": QQMusicClientUtils.randomguid(),
                        "songmid": [track_id],
                        "songtype": [0],
                    }
                    payload = QQMusicClientUtils.buildrequestdata(
                        params=params,
                        module="music.vkey.GetVkey",
                        method="UrlGetVkey",
                        credential=None,
                        common_override={"ct": "19"},
                    )
                    response = session.post(
                        QQMusicClientUtils.endpoint,
                        data=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
                            "utf-8"
                        ),
                        timeout=self.timeout,
                    )
                    response.raise_for_status()
                    row = (
                        (
                            (response.json().get("music.vkey.GetVkey.UrlGetVkey") or {}).get("data")
                            or {}
                        ).get("midurlinfo")
                        or [{}]
                    )[0]
                    candidate = row.get("purl") or row.get("wifiurl")
                    if candidate:
                        url = urljoin(QQMusicClientUtils.music_domain, candidate)
                        break
                kind = "unknown"
            elif self.source == "kugou":
                digest = hashlib.md5((track_id + "kgcloudv2").encode()).hexdigest()
                response = session.get(
                    "https://trackercdn.kugou.com/i/v2/",
                    params={
                        "cdnBackup": 1,
                        "behavior": "download",
                        "pid": 1,
                        "cmd": 21,
                        "appid": 1001,
                        "hash": track_id,
                        "key": digest,
                    },
                    timeout=self.timeout,
                )
                response.raise_for_status()
                row = response.json()
                url = (
                    row.get("url")
                    or row.get("backup_url")
                    or row.get("backupUrl")
                    or row.get("mp3Url")
                )
                kind = "unknown"
            elif self.source == "netease":
                from musicdl.modules.sources.netease import EapiCryptoUtils

                endpoint = "https://interface3.music.163.com/eapi/song/enhance/player/url/v1"
                payload = {
                    "ids": [int(track_id)],
                    "level": "standard",
                    "encodeType": "mp3",
                    "header": '{"os":"pc"}',
                }
                encrypted = EapiCryptoUtils.encryptparams(url=endpoint, payload=payload)
                response = session.post(endpoint, data={"params": encrypted}, timeout=self.timeout)
                response.raise_for_status()
                rows = response.json().get("data") or []
                row = rows[0] if rows else {}
                url = row.get("url")
                kind = "preview" if row.get("freeTrialInfo") else "unknown"
            else:
                from musicdl.modules.sources.kuwo import KuwoMusicClientUtils

                query = f"user=0&corp=kuwo&source=kwplayer_ar_5.1.0.0_B_jiakong_vh.apk&p2p=1&type=convert_url2&sig=0&format=mp3&rid={track_id}"
                response = session.get(
                    "https://mobi.kuwo.cn/mobi.s",
                    params={"f": "kuwo", "q": KuwoMusicClientUtils.encryptquery(query)},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                returned_id = re.search(r"^rid=([0-9]+)\s*$", response.text, re.MULTILINE)
                if returned_id and returned_id[1] != track_id:
                    raise AppError("recording_mismatch", "音源未返回所选歌曲")
                match = re.search(r'https?[^\s$"<>]+', response.text)
                url = match.group(0) if match else None
                kind = "unknown"
            if not url:
                raise AppError("not_playable", "平台未提供公开可播放音频，可能需要授权或暂不支持")
            return ResolvedAudio(
                url, {"User-Agent": "Mozilla/5.0", "Referer": session.headers["Referer"]}, kind
            )


class ProviderManager:
    def __init__(
        self, concurrency: int = 3, timeout: float = 12, queue_size: int = 6, sources=None
    ):
        from music.providers.public import AudiusProvider, FreeMusicArchiveProvider

        public_providers = {"audius": AudiusProvider, "fma": FreeMusicArchiveProvider}
        self.providers = {
            key: public_providers[key](timeout)
            if key in public_providers
            else OfficialProvider(key, timeout)
            for key in (sources or LEGACY_SOURCES)
        }
        self.executor = BoundedExecutor(concurrency, queue_size, "music-platform")

    async def _call(self, source: str, method: str, *args):
        if source not in self.providers:
            raise AppError("invalid_source", "不支持的音乐来源", 400)
        try:
            return await self.executor.call(getattr(self.providers[source], method), *args)
        except AppError:
            raise
        except requests.Timeout as exc:
            raise AppError("upstream_timeout", "音乐平台响应超时，请稍后重试", 504) from exc
        except requests.ConnectionError as exc:
            raise AppError(
                "upstream_network", "音乐平台网络连接失败，请检查网络后重试", 502
            ) from exc
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 502
            code = (
                "access_denied"
                if status in (401, 403)
                else "upstream_rate_limited"
                if status == 429
                else "upstream_error"
            )
            raise AppError(code, f"音乐平台请求失败，状态码 {status}") from exc
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            IndexError,
            AttributeError,
            AssertionError,
        ) as exc:
            raise AppError("upstream_changed", "音乐平台网络不可用或接口结构发生变化") from exc

    async def search(self, source: str, query: str, page: int, page_size: int):
        return await self._call(source, "search_metadata", query, page, page_size)

    async def lyrics(self, source: str, track_id: str):
        return await self._call(source, "fetch_lyrics", track_id)

    async def resolve(self, source: str, track_id: str, *, source_page_url: str | None = None):
        args = (track_id, source_page_url) if source_page_url else (track_id,)
        return await self._call(source, "resolve_audio", *args)

    def close(self):
        self.executor.close()
