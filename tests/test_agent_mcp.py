import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import update

from music.app import create_app
from music.core.config import Settings
from music.db.models import Base, Song
from music.providers import APP_SOURCES
from music.providers.official import Track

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

    async def resolve(self, *_args, **_kwargs):
        pytest.fail("Agent 搜索和试听不应解析外部音频")


@asynccontextmanager
async def system(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    # Opaque test bytes exercise HTTP Range without generating an audio recording.
    (media / "fixture.ogg").write_bytes(b"OggS0123456789")
    (media / "manifest.json").write_text(
        json.dumps(
            [
                {
                    "source": "library",
                    "source_track_id": "demo",
                    "title": "平台测试 <试听>",
                    "artist": "测试歌手",
                    "duration": 80,
                    "file": "fixture.ogg",
                    "rights": "测试文件",
                    "credit": "测试样本",
                    "reference": "https://example.test/rights",
                },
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
    app = create_app(settings, providers, migrate_on_start=False, sources=APP_SOURCES)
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
    entries = (await rpc(client, "tools/list"))["tools"]
    assert [entry["name"] for entry in entries] == [
        "search_songs",
        "recommend_songs",
        "show_player",
    ]
    assert entries[1]["inputSchema"]["properties"]["limit"]["default"] == 10
    player_uri = entries[2]["_meta"]["ui"]["resourceUri"]
    assert all(entry["_meta"]["ui"]["resourceUri"] == player_uri for entry in entries)
    assert all(entry["_meta"]["openai/outputTemplate"] == player_uri for entry in entries)
    resource = (await rpc(client, "resources/read", {"uri": player_uri}))["contents"][0]
    assert resource["mimeType"] == "text/html;profile=mcp-app"
    assert resource["_meta"]["ui"]["csp"]["resourceDomains"] == [ORIGIN]
    assert "听见播放器" in resource["text"]

    suggestions = await tool(client, "recommend_songs")
    assert len(suggestions["items"]) == 10
    browser_suggestions = await client.get("/api/agent/recommend")
    assert browser_suggestions.status_code == 200
    browser_items = browser_suggestions.json()["items"]
    assert len(browser_items) == 10
    assert all(item["web_url"].startswith(ORIGIN + "/listen?") for item in browser_items)
    searched = await tool(client, "search_songs", query="测试", source="netease", page=2)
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
    assert played["items"] == [sample, unavailable]
    assert sample["playback"] == "available" and unavailable["playback"] == "unavailable"
    for item in played["items"]:
        assert item["web_url"].startswith(ORIGIN + "/listen?")
        assert "audio_url" not in item

    listen = await client.get(sample["web_url"])
    assert listen.status_code == 200 and "&lt;试听&gt;" in listen.text
    assert '<audio controls preload="none"' in listen.text
    listen = await client.get(unavailable["web_url"])
    assert listen.status_code == 200 and "暂无网页试听" in listen.text
    assert "<audio" not in listen.text
    assert (await client.get("/listen?s=netease&t=missing")).status_code == 404

    media = await client.get(
        "/mcp-media/library/demo",
        headers={"range": "bytes=0-3", "origin": "null", "sec-fetch-site": "cross-site"},
    )
    assert media.status_code == 206 and media.content == b"OggS"
    assert media.headers["access-control-allow-origin"] == "*"
    assert media.headers["content-type"] == "audio/ogg"
    assert (await client.get("/mcp-media/netease/home-1")).status_code == 404


async def test_search_time_budget_returns_partial_and_mcp_limits_abuse(tmp_path, monkeypatch):
    monkeypatch.setattr("music.agent.catalog.SEARCH_WAIT", 0.1)
    async with system(tmp_path) as (client, service, providers):
        providers.delay = 0.2
        await verify_search_and_limits(client, service)


async def verify_search_and_limits(client, service):
    partial = await tool(client, "search_songs", query="试听")
    assert partial["status"] == "partial" and partial["retry_after_sec"] > 0
    assert [item["source"] for item in partial["items"]] == ["library"]
    await service.wait_for_idle()
    finished = await tool(client, "search_songs", query="试听")
    assert finished["status"] == "ready"
    assert {item["source"] for item in finished["items"]} == {*APP_SOURCES, "library"}

    req = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    cross = await client.post("/mcp", json=req, headers={"origin": "https://other.example"})
    assert cross.status_code == 403
    untrusted = await client.post("/mcp", json=req, headers={"host": "other.example"})
    assert untrusted.status_code >= 400
    for _ in range(56):
        assert (await client.post("/mcp", json=req)).status_code == 200
    limited = await client.post("/mcp", json=req)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
