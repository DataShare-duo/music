import asyncio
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
