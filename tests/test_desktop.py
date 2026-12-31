import asyncio
import base64
import sqlite3
import sys
import wave
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient

from music.core.config import ROOT
from music.desktop import create_desktop_app, show_window
from music.desktop_downloads import DesktopDownloads


def test_window_close_hides_until_tray_exit(tmp_path, monkeypatch):
    close_event, minimize_event = MagicMock(), MagicMock()
    window = Mock(events=SimpleNamespace(closing=close_event, minimized=minimize_event))
    tray = Mock()
    pystray = SimpleNamespace(
        Icon=Mock(return_value=tray),
        Menu=lambda *items: items,
        MenuItem=lambda title, action, **kwargs: action,
    )

    def run_gui(run_tray, **kwargs):
        run_tray()
        close = close_event.__iadd__.call_args.args[0]
        minimize = minimize_event.__iadd__.call_args.args[0]
        restore, quit_from_tray = pystray.Icon.call_args.args[3]

        assert close() is False
        window.hide.assert_called_once_with()
        window.destroy.assert_not_called()

        restore(tray, None)
        window.show.assert_called_once_with()
        window.restore.assert_called_once_with()
        minimize()
        assert window.hide.call_count == 2

        def destroy():
            assert close() is True

        window.destroy.side_effect = destroy
        quit_from_tray(tray, None)
        window.destroy.assert_called_once_with()
        assert window.hide.call_count == 2

    monkeypatch.setitem(sys.modules, "pystray", pystray)
    monkeypatch.setitem(
        sys.modules,
        "webview",
        SimpleNamespace(create_window=Mock(return_value=window), start=run_gui),
    )
    monkeypatch.setitem(sys.modules, "PIL", SimpleNamespace(Image=MagicMock()))

    show_window("http://127.0.0.1:12345", tmp_path)
    tray.run.assert_called_once_with()
    tray.stop.assert_called_once_with()
    assert [method.__name__ for method in window.expose.call_args.args] == [
        "choose_download_library",
        "local_downloads",
        "save_local_song",
    ]


def test_windows_download_saves_selected_recording_locally(tmp_path, monkeypatch):
    root = tmp_path / "授权录音"
    root.mkdir()
    source = root / "示例.wav"
    with wave.open(str(source), "wb") as fixture:
        fixture.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        fixture.writeframes(bytes(3200))
    config = tmp_path / "download-library.json"
    target = tmp_path / "本地保存.wav"
    url = "http://127.0.0.1:12345"
    window = Mock(get_current_url=Mock(return_value=url + "/"))
    window.create_file_dialog.side_effect = [(str(root),), None, (str(target),)]
    monkeypatch.setitem(
        sys.modules, "webview", SimpleNamespace(FileDialog=SimpleNamespace(FOLDER=20, SAVE=30))
    )

    desktop = DesktopDownloads(window, url, config)
    assert not desktop.local_downloads(1)["configured"]
    assert desktop.choose_download_library()["saved"]
    reopened = DesktopDownloads(window, url, config)
    (recording,) = reopened.local_downloads(1)["recordings"]
    args = (
        recording["source"],
        recording["source_track_id"],
        recording["title"],
        recording["artist"],
        recording["duration"],
    )
    assert reopened.save_local_song(*args) == {}
    assert not target.exists()
    assert reopened.save_local_song(*args) == {"saved": True}
    assert target.read_bytes() == source.read_bytes()
    assert reopened.save_local_song("kuwo", "unmapped", "别的歌曲", "测试歌手", 180)["error"]
    window.get_current_url.return_value = "https://example.test/"
    assert reopened.local_downloads(1)["error"]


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
            assert (await client.get("/downloads")).text == (await client.get("/")).text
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
