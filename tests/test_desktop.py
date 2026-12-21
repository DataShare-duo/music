import asyncio
import base64
import sqlite3
from contextlib import closing

from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient

from music.core.config import ROOT
from music.desktop import create_desktop_app


async def test_desktop_build_serves_same_origin_and_migrates_its_own_database(tmp_path, monkeypatch):
    web_database = tmp_path / "web.db"
    desktop_database = tmp_path / "听见 曲库%.db"
    shared_url = f"sqlite+aiosqlite:///{web_database.as_posix()}"
    monkeypatch.setenv("MUSIC_DATABASE_URL", shared_url)
    monkeypatch.setenv("MUSIC_MIGRATION_DATABASE_URL", shared_url)
    monkeypatch.setenv("MUSIC_DATABASE_TLS", "true")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("MUSIC_AUTO_MIGRATE=true\n", encoding="utf-8")
    dist = tmp_path / "frontend"
    dist.mkdir()
    (dist / "index.html").write_text("<title>听见音乐</title>", encoding="utf-8")
    (dist / "player.js").write_text("/* player */", encoding="utf-8")

    app = await asyncio.to_thread(create_desktop_app, desktop_database, dist)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            assert "听见音乐" in (await client.get("/")).text
            assert (await client.get("/player.js")).status_code == 200
            assert (await client.get("/api/health")).json() == {"status": "ok", "database": "ok"}
            assert (await client.get("/", headers={"Host": "example.test"})).status_code == 400
    finally:
        await app.state.db.engine.dispose()

    expected_revision = ScriptDirectory(str(ROOT / "migrations")).get_current_head()
    with closing(sqlite3.connect(desktop_database)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (expected_revision,)
    assert not app.state.settings.auto_migrate
    assert not web_database.exists()


async def test_desktop_personal_uses_local_identity_and_its_own_limits(tmp_path):
    app = await asyncio.to_thread(create_desktop_app, tmp_path / "desktop.db", tmp_path)
    path = "/api/desktop/personal"
    origin = "http://127.0.0.1"
    song = {
        "source": "qq",
        "source_track_id": "qq-song-id",
        "title": "要收藏的歌",
        "artist": "歌手",
    }
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client:

            async def call(action, data=None):
                response = await client.post(
                    path, json={"action": action, "data": data or {}}, headers={"Origin": origin}
                )
                assert response.status_code == 200, response.text
                return response.json()

            response = await client.post(
                path, json={"action": "profile.enable"}, headers={"Origin": "https://example.test"}
            )
            assert response.status_code == 403
            assert not (await call("profile.get"))["active"]
            assert (await call("profile.enable"))["active"]
            for kind in ("favorite", "like"):
                await call("mark.set", {"kind": kind, "value": True, "song": song, "opId": kind})
            picture = base64.b64encode(b"\xff\xd8\xff" + b"\x00" * 17000).decode()
            await call("avatar.set", {"base64": picture, "mime": "image/jpeg"})
            view = await call("avatar.get")
            assert view["avatar"] == "data:image/jpeg;base64," + picture
            assert view["favorite"][0]["key"] == view["like"][0]["key"] == "qq:qq-song-id"

            async def history(kind, epoch, operation):
                return await call("history.sync", {"kind": kind, "epoch": epoch, "ops": [operation]})

            recent = await history(
                "recent", 0, {"type": "put", "id": "recent-1", "at": 1000, "song": song}
            )
            assert recent["recent"]["items"][0]["song"]["title"] == song["title"]
            assert (await history("recent", 0, {"type": "clear", "id": "recent-clear"}))["recent"] == {
                "epoch": 1,
                "items": [],
            }
            search = await history(
                "search", 0, {"type": "put", "id": "search-1", "at": 1000, "query": "听见"}
            )
            assert search["search"]["items"][0]["query"] == "听见"
    finally:
        await app.state.db.engine.dispose()
