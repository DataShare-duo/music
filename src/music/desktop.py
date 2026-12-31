"""Windows launcher for the bundled web player and its local backend."""

import ctypes
import errno
import logging
import os
import socket
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from urllib.request import ProxyHandler, build_opener

import uvicorn
from fastapi import FastAPI, Request
from sqlalchemy.engine import URL
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from music.api.desktop import router as desktop_router
from music.api.desktop_cloud import DesktopAccount
from music.api.desktop_cloud import router as cloud_router
from music.application import create_app, migrate
from music.core.config import ROOT, Settings
from music.desktop_downloads import DesktopDownloads
from music.providers import APP_SOURCES

TITLE = "听见音乐"
LOG = logging.getLogger(__name__)
LOOPBACK = "127.0.0.1"


class DesktopSettings(Settings):
    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        # Desktop startup must never pick up a developer or deployment database.
        return (init_settings,)


def create_desktop_app(db_path: Path, frontend_dist: Path) -> FastAPI:
    settings = DesktopSettings(
        database_url=URL.create("sqlite+aiosqlite", database=str(db_path)).render_as_string(),
        cors_origins=[],
        frontend_dist=frontend_dist,
    )
    web_assets = StaticFiles(directory=settings.frontend_dist, html=True)
    migrate(settings.database_url, use_environment=False)
    app = create_app(settings=settings, sources=APP_SOURCES)
    app.state.desktop_account = DesktopAccount(db_path.with_name("cloud-session.dpapi"))
    app.include_router(desktop_router)
    app.include_router(cloud_router)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[LOOPBACK])

    @app.api_route("/downloads", methods=["GET", "HEAD"], include_in_schema=False)
    async def downloads(request: Request):
        return await web_assets.get_response("index.html", request.scope)

    app.mount("/", web_assets, name="desktop")
    return app


class AlreadyRunning(Exception):
    pass


@contextmanager
def instance_lock(data_dir: Path) -> Iterator[None]:
    import msvcrt

    with (data_dir / "desktop.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise AlreadyRunning from exc
            raise
        yield


@contextmanager
def running_backend(app: FastAPI) -> Iterator[str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((LOOPBACK, 0))
        port = listener.getsockname()[1]
        url = f"http://{LOOPBACK}:{port}"
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=LOOPBACK,
                port=port,
                loop="asyncio",
                http="h11",
                ws="none",
                lifespan="on",
                log_config=None,
                access_log=False,
                proxy_headers=False,
                timeout_graceful_shutdown=8,
            )
        )
        worker = Thread(
            target=server.run, kwargs={"sockets": [listener]}, name="music-backend", daemon=True
        )
        worker.start()
        try:
            wait_for_health(url, worker)
            LOG.info("桌面后端已启动 %s", url)
            yield url
        finally:
            server.should_exit = True
            worker.join(timeout=15)
            if worker.is_alive():
                LOG.warning("等待桌面后端退出超时")
            else:
                LOG.info("桌面后端已退出")


def wait_for_health(url: str, worker: Thread) -> None:
    opener = build_opener(ProxyHandler({}))
    deadline = monotonic() + 25
    while worker.is_alive() and monotonic() < deadline:
        try:
            with opener.open(f"{url}/api/health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        sleep(0.15)
    raise RuntimeError("本地音乐服务启动失败，请查看日志")


def require_webview2() -> None:
    import winreg

    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, key in (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{client}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\{client}"),
    ):
        try:
            with winreg.OpenKey(hive, key) as registry_key:
                version, _ = winreg.QueryValueEx(registry_key, "pv")
            if version and version != "0.0.0.0":
                return
        except FileNotFoundError:
            continue
    raise RuntimeError("缺少 Microsoft Edge WebView2 Runtime，请安装后重新打开")


def show_window(url: str, data_dir: Path) -> None:
    import pystray
    import webview
    from PIL import Image

    icon_file = ROOT / "packaging" / "music.ico"
    window = webview.create_window(TITLE, url, width=1200, height=820, min_size=(680, 500))
    downloads = DesktopDownloads(window, url, data_dir / "download-library.json")
    window.expose(
        downloads.choose_download_library, downloads.local_downloads, downloads.save_local_song
    )
    quitting = Event()

    def restore_window(icon, item):
        window.show()
        window.restore()

    def close_to_tray():
        if quitting.is_set():
            return True
        window.hide()
        return False  # Cancel pywebview's close so playback and the backend stay alive.

    def exit_window(icon, item):
        quitting.set()
        window.destroy()

    with Image.open(icon_file) as source:
        image = source.convert("RGBA")
    tray = pystray.Icon(
        "datashare-music",
        image,
        TITLE,
        pystray.Menu(
            pystray.MenuItem("打开听见音乐", restore_window, default=True),
            pystray.MenuItem("退出", exit_window),
        ),
    )
    window.events.closing += close_to_tray
    window.events.minimized += window.hide
    try:
        webview.start(
            tray.run,
            gui="edgechromium",
            private_mode=False,
            storage_path=str(data_dir / "webview"),
            icon=str(icon_file),
        )
    finally:
        tray.stop()


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("听见音乐桌面启动器仅支持 Windows")

    log_file = None
    try:
        data_dir = Path(os.environ["LOCALAPPDATA"]) / "DataShare" / "Music"
        data_dir.mkdir(parents=True, exist_ok=True)
        with instance_lock(data_dir):
            log_file = data_dir / "desktop.log"
            for stream in ("stdout", "stderr"):
                if getattr(sys, stream) is None:
                    setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(name)s %(message)s",
                handlers=[
                    RotatingFileHandler(
                        log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
                    )
                ],
                force=True,
            )
            require_webview2()
            app = create_desktop_app(data_dir / "music.db", ROOT / "frontend" / "dist")
            with running_backend(app) as url:
                show_window(f"{url}/#desktop-key={app.state.desktop_account.key}", data_dir)
        return 0
    except AlreadyRunning:
        ctypes.windll.user32.MessageBoxW(0, "听见音乐已运行，请从系统托盘打开", TITLE, 0x40040)
        return 0
    except Exception as exc:
        LOG.exception("桌面启动失败")
        message = f"听见音乐启动失败\n{exc}"
        if log_file is not None:
            message += f"\n\n日志：{log_file}"
        ctypes.windll.user32.MessageBoxW(0, message, TITLE, 0x40010)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
