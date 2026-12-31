import asyncio
import json
import wave
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from sqlalchemy import update

from music.app import create_app
from music.core.config import Settings
from music.core.verification import FullAudioUnavailable, VerifiedAudio
from music.db.models import Base, Song
from music.providers import APP_SOURCES
from music.providers.official import ResolvedAudio, Track

pytest.importorskip("mcp")

ORIGIN = "https://music-share.bot.cd"
HEADERS = {
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-11-25",
}


class MetadataProviders:
    providers = dict.fromkeys(APP_SOURCES, True)
    delay = 0

    async def search(self, source, query, page, size):
        await asyncio.sleep(self.delay)
        return [
            Track(source, str(page * 100 + index), f"{query} {index}", "测试歌手", duration=80)
            for index in range(size)
        ]

    async def resolve(self, source, track_id, source_page_url=None):
        return ResolvedAudio(
            f"https://audio.example/{source}/{track_id}.mp3",
            {"User-Agent": "Mozilla/5.0"},
            "full",
        )


class FakeStream:
    def __init__(self, status=200, data=b"ID3test-audio"):
        self.response = httpx.Response(
            status,
            headers={"content-type": "audio/mpeg", "content-length": str(len(data))},
        )
        self.data = data
        self.closed = False

        async def chunks():
            yield self.data

        self.iterator = chunks()

    async def close(self):
        self.closed = True


class FakeProxy:
    def __init__(self):
        self.calls = []
        self.streams = []

    async def open(self, url, headers, range_header=None, *, https_only=False):
        self.calls.append((url, range_header))
        stream = FakeStream()
        self.streams.append(stream)
        return stream


@asynccontextmanager
async def system(tmp_path, extra_media=()):
    media = tmp_path / "media"
    media.mkdir()
    # Silent PCM exercises the audio parser and Range response.
    with wave.open(str(media / "fixture.wav"), "wb") as silent:
        silent.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        silent.writeframes(bytes(3200))
    (media / "broken.wav").write_bytes(b"not audio")
    sample = {
        "source": "library",
        "source_track_id": "demo",
        "title": "平台测试 <试听>",
        "artist": "测试歌手",
        "duration": 80,
        "file": "fixture.wav",
        "rights": "测试文件",
        "credit": "测试样本",
        "reference": "https://example.test/rights",
        "tags": ["轻音乐"],
    }
    (media / "manifest.json").write_text(
        json.dumps(
            [
                sample,
                {
                    **sample,
                    "source_track_id": "broken",
                    "title": "损坏的文件",
                    "file": "broken.wav",
                },
                *(sample | entry for entry in extra_media),
            ]
        ),
        encoding="utf-8",
    )
    widget = tmp_path / "player.html"
    widget.write_text("<!doctype html><title>听见播放器</title>", encoding="utf-8")
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'agent.db').as_posix()}",
        keywords=[],
        mcp_enabled=True,
        mcp_public_origin=ORIGIN,
        mcp_media_dir=media,
        mcp_widget_path=widget,
    )
    providers = MetadataProviders()
    app = create_app(settings, providers, FakeProxy(), migrate_on_start=False, sources=APP_SOURCES)
    service = app.state.service
    async with app.state.db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with app.router.lifespan_context(app):
        ids = await service.upsert_tracks(
            [Track("netease", f"home-{i}", f"首页曲目 {i}", "测试歌手") for i in range(12)],
            recommended=True,
            verify=False,
        )
        async with app.state.db.sessions() as db:
            await db.execute(
                update(Song)
                .where(Song.id.in_(ids))
                .values(
                    verification_state="available",
                    verified_track={"source": "netease"},
                    audio_duration=80,
                )
            )
            await db.commit()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers=HEADERS
        ) as client:
            yield client, service, providers


async def rpc(client, method, params=None, **kwargs):
    response = await client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kwargs
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    return payload["result"]


async def tool(client, name, **arguments):
    response = await rpc(client, "tools/call", {"name": name, "arguments": arguments})
    assert not response.get("isError"), response
    return response["structuredContent"]


async def test_remote_tools_widget_and_listen_use_same_track_identity(tmp_path):
    async with system(tmp_path) as (client, _, _):
        await verify_remote_tools(client)


async def verify_remote_tools(client):
    handshake = await rpc(
        client,
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "agent-smoke-test", "version": "1"},
        },
    )
    assert handshake["serverInfo"]["name"] == "tingjian-music"
    assert "再调用一次 recommend_songs" in handshake["instructions"]
    tools = (await rpc(client, "tools/list"))["tools"]
    catalog_tool = next(entry for entry in tools if entry["name"] == "list_catalog")
    assert "ui" not in (catalog_tool.get("_meta") or {})
    entries = [entry for entry in tools if entry["name"] != "list_catalog"]
    assert [entry["name"] for entry in entries] == [
        "search_songs",
        "recommend_songs",
        "show_player",
    ]
    assert "已核验可播放" in entries[0]["description"]
    assert entries[0]["inputSchema"]["properties"]["include_unverified"]["default"] is False
    assert "再调用一次获得去重合并后的播放器" in entries[1]["description"]
    assert entries[1]["inputSchema"]["properties"]["limit"]["default"] == 10
    player_uri = entries[2]["_meta"]["ui"]["resourceUri"]
    assert all(entry["_meta"]["ui"]["resourceUri"] == player_uri for entry in entries)
    assert all(entry["_meta"]["openai/outputTemplate"] == player_uri for entry in entries)
    assert all(
        entry["_meta"]["openai/ui"]["preferredModelDisplayMode"] == "inline" for entry in entries
    )
    resource = (await rpc(client, "resources/read", {"uri": player_uri}))["contents"][0]
    assert resource["mimeType"] == "text/html;profile=mcp-app"
    assert resource["_meta"]["ui"]["csp"]["resourceDomains"] == [ORIGIN]
    assert resource["_meta"]["openai/ui"] == {
        "availableDisplayModes": ["inline", "fullscreen"],
        "preferredDisplayMode": "inline",
    }
    assert "听见播放器" in resource["text"]

    suggestions = await tool(client, "recommend_songs")
    assert suggestions["status"] == "ready"
    assert len(suggestions["items"]) == 10
    assert suggestions["message"] == ""
    assert suggestions["retry_after_sec"] == 0
    assert suggestions["follow_up"] is None
    for row in suggestions["items"]:
        assert row["playback"] == "available"
        assert row["web_url"].startswith(ORIGIN + "/?play=1&")
    browser_suggestions = await client.get("/api/agent/recommend")
    assert browser_suggestions.status_code == 200
    browser = browser_suggestions.json()
    assert browser["status"] == "ready"
    assert len(browser["items"]) == 10
    assert all(row["playback"] == "available" for row in browser["items"])

    work = await tool(client, "recommend_songs", scene="工作", artist="测试歌手")
    assert [row["source_track_id"] for row in work["items"]] == ["demo"]
    assert work["items"][0]["playback"] == "available"
    assert work["follow_up"] == {"scene": "工作", "genre": "", "artist": "测试歌手", "limit": 10}

    unmatched = await tool(client, "recommend_songs", genre="不存在的曲风")
    assert unmatched["status"] == "partial" and unmatched["items"] == []
    unmatched = await tool(
        client, "recommend_songs", **unmatched["follow_up"], extra_keywords=["不存在的关键词"]
    )
    assert unmatched["status"] == "empty" and unmatched["items"] == []
    assert unmatched["follow_up"] is None

    searched = await tool(
        client, "search_songs", query="测试", source="netease", page=2, include_unverified=True
    )
    assert searched["page"] == 2 and searched["has_more"]
    assert len(searched["items"]) == 20
    sample = (await tool(client, "search_songs", query="试听", source="library"))["items"][0]
    browser_search = await client.get(
        "/api/agent/search", params={"query": "试听", "source": "library"}
    )
    assert browser_search.json()["items"] == [sample]
    assert (await client.get("/api/agent/search", params={"query": "  "})).status_code == 422
    unavailable = searched["items"][0]
    keys = [
        {"source": row["source"], "source_track_id": row["source_track_id"]}
        for row in (sample, unavailable)
    ]
    played = await tool(client, "show_player", tracks=keys)
    assert played["items"] == [sample]
    assert sample["playback"] == "available" and unavailable["playback"] == "unavailable"
    unavailable_player = await tool(client, "show_player", tracks=[keys[1]])
    assert unavailable_player["status"] == "empty" and unavailable_player["items"] == []
    for item in played["items"]:
        url = urlsplit(item["web_url"])
        assert url.path == "/" and url.netloc == urlsplit(ORIGIN).netloc
        assert parse_qs(url.query) == {
            "play": ["1"],
            "s": [item["source"]],
            "t": [item["source_track_id"]],
        }
        assert "audio_url" not in item

    track = await client.get("/api/agent/track?s=library&t=demo")
    assert track.json() == sample
    assert sample["duration"] == pytest.approx(0.2)
    broken = await client.get("/api/agent/track?s=library&t=broken")
    assert broken.json()["playback"] == "unavailable"
    assert (await client.get("/api/agent/track?s=library&t=missing")).status_code == 404
    listen = await client.get("/listen?s=library&t=demo")
    assert listen.status_code == 200 and "&lt;试听&gt;" in listen.text
    assert '<audio controls preload="none"' in listen.text
    listen = await client.get(
        f"/listen?s={unavailable['source']}&t={unavailable['source_track_id']}"
    )
    assert listen.status_code == 200 and "暂无网页试听" in listen.text
    assert "<audio" not in listen.text
    assert (await client.get("/listen?s=netease&t=missing")).status_code == 404

    media = await client.get(
        "/mcp-media/library/demo",
        headers={"range": "bytes=0-3", "origin": "null", "sec-fetch-site": "cross-site"},
    )
    assert media.status_code == 206 and media.content == b"RIFF"
    assert media.headers["access-control-allow-origin"] == "*"
    assert media.headers["content-type"] == "audio/wav"
    assert (await client.get("/mcp-media/library/broken")).status_code == 404

    verified = await client.get(
        "/mcp-media/netease/home-0",
        headers={"origin": "null", "sec-fetch-site": "cross-site"},
    )
    assert verified.status_code == 200 and verified.content == b"ID3test-audio"
    assert verified.headers["access-control-allow-origin"] == "*"
    assert verified.headers["content-type"] == "audio/mpeg"


async def test_download_uses_only_enabled_library_files(tmp_path):
    shared = {
        "source_track_id": "download",
        "title": "听见：测试/曲目",
        "downloadable": True,
    }
    async with system(tmp_path, [shared]) as (client, _, _):
        listing = (await client.get("/api/song-downloads")).json()
        assert [row["source_track_id"] for row in listing["recordings"]] == ["download"]
        path = "/api/song-downloads/library/download"
        info = (await client.get(path + "/info")).json()
        assert info["file_name"] == "听见：测试_曲目 - 测试歌手.wav"
        assert info["media_type"] == "audio/wav"
        head = await client.head(path)
        assert head.status_code == 200 and not head.content
        assert head.headers["content-length"] == str(info["size"])
        assert unquote(head.headers["content-disposition"]).endswith(info["file_name"])
        media = await client.get(path, headers={"range": "bytes=0-3"})
        assert media.status_code == 206 and media.content == b"RIFF"
        assert "下载录音" in (await client.get("/listen?s=library&t=download")).text

        assert (await client.head("/mcp-media/library/demo")).status_code == 200
        for unavailable in ("library/demo", "library/broken", "netease/home-1"):
            response = await client.get("/api/song-downloads/" + unavailable + "/info")
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "download_unavailable"
        assert (await client.get("/api/song-downloads?page=0")).status_code == 422
        assert (await client.get("/api/song-downloads/library/has%20space/info")).status_code == 422


async def test_random_playlist_only_returns_available_tracks_and_handles_removed_files(tmp_path):
    extra_media = [
        {"source_track_id": f"piano-{index}", "title": f"钢琴曲 {index}"} for index in range(12)
    ]
    async with system(tmp_path, extra_media) as (client, _, _):
        result = await tool(client, "recommend_songs")
        assert result["follow_up"] is None
        assert len(result["items"]) == 10
        assert len({row["source_track_id"] for row in result["items"]}) == 10
        for row in result["items"]:
            assert row["playback"] == "available"
            assert row["web_url"].startswith(ORIGIN + "/?play=1&")
            assert (
                await client.head(f"/mcp-media/{row['source']}/{row['source_track_id']}")
            ).is_success

        library = await tool(client, "search_songs", query="钢琴曲", source="library")
        assert len(library["items"]) == 12
        assert all(row["playback"] == "available" for row in library["items"])

        (tmp_path / "media" / "fixture.wav").unlink()
        library = await tool(client, "search_songs", query="钢琴曲", source="library")
        assert library["status"] == "empty" and library["items"] == []

        # Verified database tracks keep filling the playlist through the live source.
        remaining = await tool(client, "recommend_songs", limit=5)
        assert len(remaining["items"]) == 5
        assert all(row["source"] == "netease" for row in remaining["items"])
        assert all(row["playback"] == "available" for row in remaining["items"])


async def test_recommendation_supplements_once_and_preserves_verified_matches(tmp_path):
    extra_media = [
        {"source_track_id": "piano", "title": "钢琴曲", "tags": ["钢琴", "纯音乐"]},
        {"source_track_id": "ambient", "title": "氛围曲", "tags": ["纯音乐"]},
        {"source_track_id": "strings", "title": "弦乐曲", "tags": ["纯音乐"]},
        {"source_track_id": "other", "artist": "其他歌手", "tags": ["钢琴"]},
    ]
    async with system(tmp_path, extra_media) as (client, _, _):
        first = await tool(client, "recommend_songs", scene="工作", artist="测试歌手", limit=3)
        assert [item["source_track_id"] for item in first["items"]] == ["demo"]
        params = first["follow_up"]
        assert params == {"scene": "工作", "genre": "", "artist": "测试歌手", "limit": 3}

        keywords = ["轻音乐", "钢琴", "纯音乐", "钢琴"]
        final = await tool(client, "recommend_songs", **params, extra_keywords=keywords)
        assert final["follow_up"] is None and final["status"] == "ready"
        assert [item["source_track_id"] for item in final["items"]] == ["demo", "piano", "ambient"]
        assert all(item["playback"] == "available" for item in final["items"])
        http_params = [*params.items(), *(("extra_keywords", word) for word in keywords)]
        response = await client.get("/api/agent/recommend", params=http_params)
        assert response.json() == final

        short = await tool(client, "recommend_songs", **params, extra_keywords=["轻音乐"])
        assert short["items"] == first["items"] and short["follow_up"] is None
        enough = await tool(client, "recommend_songs", **(params | {"limit": 1}))
        assert enough["items"] == first["items"] and enough["follow_up"] is None
        invalid = await client.get("/api/agent/recommend", params=[("extra_keywords", "钢琴")] * 7)
        assert invalid.status_code == 422


async def test_agent_playable_search_filters_before_pagination(tmp_path, monkeypatch):
    extra_media = [
        {"source_track_id": f"piano-{index}", "title": f"钢琴曲 {index}", "tags": ["钢琴"]}
        for index in range(21)
    ]
    async with system(tmp_path, extra_media) as (client, service, _):
        metadata_search = AsyncMock(side_effect=AssertionError("Verified searches use the catalog"))
        monkeypatch.setattr(service, "search", metadata_search)

        first = await tool(client, "search_songs", query="钢琴曲")
        assert first["has_more"] and len(first["items"]) == 20
        assert all(row["playback"] == "available" for row in first["items"])
        second = await client.get("/api/agent/search", params={"query": "钢琴曲", "page": 2})
        assert second.status_code == 200
        assert len(second.json()["items"]) == 1
        assert second.json()["has_more"] is False

        empty = await tool(client, "search_songs", query="周杰伦")
        assert empty["status"] == "empty" and empty["items"] == []
        assert empty["retry_after_sec"] == 0 and not empty["has_more"]
        result = await tool(client, "recommend_songs", artist="周杰伦")
        final = await tool(
            client, "recommend_songs", **result["follow_up"], extra_keywords=["钢琴"]
        )
        assert final["status"] == "empty" and final["items"] == [] and final["follow_up"] is None
        metadata_search.assert_not_awaited()


async def test_verified_catalog_tracks_live_verification_and_keeps_streams_private(tmp_path):
    async with system(tmp_path) as (client, service, _):
        tracks = [Track("kuwo", str(i), f"测试录音 {i}", "测试歌手") for i in range(10)]
        ids = await service.upsert_tracks(tracks, verify=False)
        before = await tool(client, "list_catalog")
        assert before["total"] == 13 and before["playable_count"] == 13
        assert not before["has_more"]
        private_link = ResolvedAudio(
            "https://audio.example/recording?ticket=private", {"Referer": "private"}, "full"
        )
        for song_id, track in zip(ids, tracks, strict=True):
            await service.save_verified(song_id, VerifiedAudio(track, private_link, 80))
        alias = Track("netease", "duplicate", tracks[0].title, tracks[0].artist)
        (alias_id,) = await service.upsert_tracks([alias], verify=False)
        await service.save_verified(alias_id, VerifiedAudio(tracks[0], private_link, 80))

        first = await tool(client, "list_catalog")
        assert first["total"] == 23 and first["playable_count"] == 23
        assert first["has_more"] and len(first["items"]) == 20
        assert "private" not in json.dumps(first)
        assert (await client.get("/api/agent/catalog")).json() == first
        second = await tool(client, "list_catalog", page=2)
        assert second["total"] == 23 and not second["has_more"]
        assert len(second["items"]) == 3
        assert len({s["web_url"] for s in first["items"] + second["items"]}) == 23
        assert (await client.get("/api/agent/catalog?page=0")).status_code == 422
        grouped = await tool(client, "list_catalog", query="测试录音", source="kuwo")
        assert grouped["total"] == 10 and grouped["playable_count"] == 10
        assert all(item["playback"] == "available" for item in grouped["items"])
        searched = await tool(client, "search_songs", query="测试录音")
        assert len(searched["items"]) == 10
        assert all(item["playback"] == "available" for item in searched["items"])

        await service.save_verified(ids[1], VerifiedAudio(tracks[1], private_link, 81))
        updated = await tool(client, "list_catalog", query="测试录音 1")
        assert updated["total"] == 1 and updated["items"][0]["duration"] == 81
        await service.hide_song(ids[1], FullAudioUnavailable())
        assert (await tool(client, "list_catalog", query="测试录音 1"))["total"] == 0


async def test_verified_song_streams_live_audio_without_a_local_file(tmp_path):
    async with system(tmp_path) as (client, service, _):
        original = Track("kuwo", "original", "动态入库", "测试歌手")
        (song_id,) = await service.upsert_tracks([original], verify=False)
        recorded = Track("netease", "master", original.title, original.artist)
        verified = VerifiedAudio(recorded, ResolvedAudio("https://audio.example/live", {}), 0.2)
        await service.save_verified(song_id, verified)

        initial = await tool(client, "list_catalog", query=original.title)
        assert initial["total"] == initial["playable_count"] == 1
        assert initial["items"][0]["playback"] == "available"

        filtered = await tool(client, "search_songs", query=original.title, source="kuwo")
        assert filtered["items"][0]["source_track_id"] == "original"
        assert filtered["items"][0]["playback"] == "available"

        media = await client.get("/mcp-media/kuwo/original")
        assert media.status_code == 200 and media.content == b"ID3test-audio"

        await service.hide_song(song_id, FullAudioUnavailable())
        assert (await tool(client, "list_catalog", query=original.title))["total"] == 0
        assert (await client.get("/mcp-media/kuwo/original")).status_code == 404


async def test_only_verified_full_tracks_are_playable(tmp_path):
    async with system(tmp_path) as (client, service, _):
        ids = await service.upsert_tracks(
            [
                Track("kuwo", "duet", "测试合唱", "主唱、合作者", album="精选合集", duration=79),
                Track("kuwo", "no-duration", "测试片段", "主唱"),
                Track("kuwo", "disabled", "测试旧来源", "主唱"),
                Track("kuwo", "unverified", "测试待验证", "主唱"),
            ],
            recommended=False,
            verify=False,
        )
        async with service.db.sessions() as db:
            await db.execute(
                update(Song)
                .where(Song.id.in_(ids[:3]))
                .values(
                    verification_state="available",
                    verified_track={"source": "kuwo"},
                    audio_duration=80,
                )
            )
            await db.execute(update(Song).where(Song.id == ids[1]).values(audio_duration=0))
            await db.execute(
                update(Song).where(Song.id == ids[2]).values(verified_track={"source": "qq"})
            )
            await db.commit()

        song = (await client.get("/api/agent/track?s=kuwo&t=duet")).json()
        assert song["source_track_id"] == "duet" and song["duration"] == 80
        assert song["playback"] == "available" and "audio_url" not in song
        assert song["web_url"] == ORIGIN + "/?play=1&s=kuwo&t=duet"

        catalog = await tool(client, "list_catalog", query="主唱")
        assert catalog["items"] == [song] and catalog["playable_count"] == 1
        searched = await tool(client, "search_songs", query="主唱 精选")
        assert [row["source_track_id"] for row in searched["items"]] == ["duet"]
        assert (await tool(client, "search_songs", query="主唱", source="netease"))["items"] == []

        keys = [{"source": "kuwo", "source_track_id": "duet"}]
        played = await tool(client, "show_player", tracks=keys)
        assert [row["source_track_id"] for row in played["items"]] == ["duet"]

        media = await client.get("/mcp-media/kuwo/duet")
        assert media.status_code == 200 and media.content == b"ID3test-audio"

        async with service.db.sessions() as db:
            await db.execute(
                update(Song).where(Song.id == ids[0]).values(verification_state="unavailable")
            )
            await db.commit()
        assert (await tool(client, "show_player", tracks=keys))["items"] == []
        assert (await tool(client, "search_songs", query="主唱"))["items"] == []
        withdrawn = await client.get("/api/agent/track?s=kuwo&t=duet")
        assert withdrawn.json()["playback"] == "unavailable"


async def test_matching_recording_is_shared_across_source_ids_without_duplicate_rows(tmp_path):
    media = [
        {
            "source_track_id": "match",
            "title": "合并测试",
            "artist": "录音歌手",
            "downloadable": True,
        }
    ]
    async with system(tmp_path, media) as (client, service, _):
        ids = await service.upsert_tracks(
            [
                Track("netease", "same", "合并测试", "录音歌手"),
                Track("netease", "live", "合并测试 (Live)", "录音歌手"),
                Track("netease", "other", "合并测试", "其他歌手"),
            ],
            verify=False,
        )
        async with service.db.sessions() as db:
            await db.execute(
                update(Song)
                .where(Song.id.in_(ids))
                .values(
                    verification_state="available",
                    verified_track={"source": "netease"},
                    audio_duration=0.2,
                )
            )
            await db.commit()

        songs = await tool(client, "search_songs", query="合并测试")
        by_id = {song["source_track_id"]: song for song in songs["items"]}
        assert "match" in by_id and by_id["match"]["playback"] == "available"
        assert "live" in by_id and by_id["live"]["playback"] == "available"
        assert "other" in by_id and by_id["other"]["playback"] == "available"
        # The title-matched recording is shared, so the original source ID collapses into it.
        assert "same" not in by_id

        source = await tool(client, "search_songs", query="合并测试", source="netease")
        source_by_id = {song["source_track_id"]: song for song in source["items"]}
        assert source_by_id["same"]["playback"] == "available"
        assert (await client.get("/api/agent/track?s=netease&t=same")).json() == source_by_id[
            "same"
        ]

        media = await client.get("/mcp-media/netease/same", headers={"range": "bytes=0-3"})
        assert media.status_code == 206 and media.content == b"RIFF"
        for track_id in ("live", "other"):
            response = await client.get(f"/mcp-media/netease/{track_id}")
            assert response.status_code == 200 and response.content == b"ID3test-audio"

        direct = "/api/song-downloads/netease/same"
        assert (await client.get(direct + "/info")).json()["file_name"] == "合并测试 - 录音歌手.wav"
        download = await client.get(direct, headers={"range": "bytes=0-3"})
        assert download.status_code == 206 and download.content == b"RIFF"
        assert (await client.head("/api/song-downloads/netease/live")).status_code == 404
        assert (await client.head("/api/song-downloads/netease/other")).status_code == 404


async def test_verified_fallback_source_uses_one_shared_recording(tmp_path):
    media = [{"source": "kuwo", "source_track_id": "master", "title": "跨源录音"}]
    async with system(tmp_path, media) as (client, service, _):
        ids = await service.upsert_tracks(
            [Track("netease", "original", "跨源录音", "测试歌手")], verify=False
        )
        async with service.db.sessions() as db:
            await db.execute(
                update(Song)
                .where(Song.id.in_(ids))
                .values(
                    verification_state="available",
                    verified_track={"source": "kuwo", "source_track_id": "master"},
                    audio_duration=0.2,
                )
            )
            await db.commit()
        merged = await tool(client, "search_songs", query="跨源录音")
        assert [song["source_track_id"] for song in merged["items"]] == ["master"]
        inventory = await tool(client, "list_catalog", query="跨源录音")
        assert inventory["total"] == inventory["playable_count"] == 1
        assert inventory["items"] == merged["items"]
        filtered = await tool(client, "search_songs", query="跨源录音", source="netease")
        assert filtered["items"][0]["playback"] == "available"
        assert filtered["items"][0]["source_track_id"] == "original"
        media_response = await client.head("/mcp-media/netease/original")
        assert media_response.status_code == 200
        assert media_response.headers["content-type"] == "audio/wav"


async def test_search_time_budget_returns_partial_and_mcp_limits_abuse(tmp_path, monkeypatch):
    monkeypatch.setattr("music.agent.catalog.SEARCH_WAIT", 0.1)
    async with system(tmp_path) as (client, service, providers):
        providers.delay = 0.2
        await verify_search_and_limits(client, service)


async def verify_search_and_limits(client, service):
    partial = await tool(client, "search_songs", query="试听", include_unverified=True)
    assert partial["status"] == "partial" and partial["retry_after_sec"] > 0
    assert [item["source"] for item in partial["items"]] == ["library"]
    await service.wait_for_idle()
    finished = await tool(client, "search_songs", query="试听", include_unverified=True)
    assert finished["status"] == "ready"
    assert {item["source"] for item in finished["items"]} == {*APP_SOURCES, "library"}

    req = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    cross = await client.post("/mcp", json=req, headers={"origin": "https://other.example"})
    assert cross.status_code == 403
    untrusted = await client.post("/mcp", json=req, headers={"host": "other.example"})
    assert untrusted.status_code >= 400
    assert (await client.get("/api/agent/catalog")).status_code == 200
    for _ in range(55):
        assert (await client.post("/mcp", json=req)).status_code == 200
    limited = await client.post("/mcp", json=req)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
