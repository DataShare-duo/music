from uuid import uuid4

import httpx
from test_api import FakeProbe, FakeProviders, FakeProxy

from music.application import create_app
from music.core.config import Settings
from music.db.models import Base, SongStats


class RegionalCatalog(FakeProviders):
    providers = {"kuwo": True, "netease": True, "kugou": True}

    async def search(self, source, query, page, size):
        if source == "kugou":
            return []
        return await super().search(source, query, page, size)


async def test_web_search_recovers_missing_regional_id_and_counts_only_real_playback(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'browser.db'}",
        mobile_public=True,
        mail_code_secret="test email code secret",
        _env_file=None,
    )
    providers = RegionalCatalog()
    app = create_app(settings, providers, FakeProxy(), migrate_on_start=False, probe=FakeProbe())
    async with app.state.db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://music.test"
        ) as client,
    ):
        path = "/api/web/songs/search/playbacks"
        body = {
            "source": "kugou",
            "source_track_id": "localhash",
            "title": "测试歌曲 3",
            "artist": "测试歌手",
            "duration": 90,
            "client_request_id": str(uuid4()),
        }
        for changes in ({"title": "测试歌曲 3 (Live)"}, {"artist": "其他歌手"}, {"duration": 20}):
            mismatch = await client.post(path, json={**body, **changes})
            assert mismatch.status_code == 409
            assert mismatch.json()["error"]["code"] == "recording_unavailable"
        invalid = await client.post(path, json={**body, "audio_url": "http://example.com"})
        assert invalid.status_code == 422
        assert not providers.resolutions
        reply = await client.post(path, json=body)
        assert reply.status_code == 200, reply.text
        session = reply.json()
        assert session["play_source"] == "netease"
        assert "audio_url" not in session
        assert (await client.post(path, json=body)).json()["id"] == session["id"]
        assert providers.resolutions == [("netease", "3")]
        async with app.state.db.sessions() as db:
            stats = await db.get(SongStats, session["song_id"])
            assert stats.click_count == stats.listen_count == 0
        assert (await client.get(session["stream_url"])).status_code == 200
        for _ in range(2):
            assert (
                await client.post("/api/playbacks/" + session["id"] + "/started")
            ).status_code == 200
        async with app.state.db.sessions() as db:
            stats = await db.get(SongStats, session["song_id"])
            assert stats.click_count == stats.listen_count == 1

        exact = await client.post(
            path,
            json={
                **body,
                "source": "kuwo",
                "source_track_id": "4",
                "client_request_id": str(uuid4()),
            },
        )
        assert exact.json()["play_source"] == "kuwo"
        assert providers.resolutions[-1] == ("kuwo", "4")
