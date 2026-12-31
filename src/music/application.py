import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.routing import Route

from music import __author__
from music.api.desktop import browser_playback
from music.api.mobile import public_pages
from music.api.mobile import router as mobile_router
from music.api.native import router as native_router
from music.api.routes import router
from music.api.web_account import router as account_router
from music.api.web_playback import router as web_playback_router
from music.core.access import AccessMiddleware
from music.core.audio_probe import AudioProbe
from music.core.config import ROOT, Settings
from music.core.errors import AppError, error_handler
from music.core.lyrics import LyricsService
from music.core.streaming import AudioProxy
from music.db.models import MobileAccount, MobileRegistration, MobileSession
from music.db.session import Database
from music.mobile_auth import MobileAuth
from music.mobile_mail import MobileMailer
from music.personal import PersonalService
from music.providers import APP_SOURCES
from music.providers.official import ProviderManager
from music.service import MusicService


def migrate(url, *, use_environment=True):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["use_environment"] = use_environment
    command.upgrade(config, "head")


def create_app(
    settings=None,
    providers=None,
    proxy=None,
    migrate_on_start=None,
    probe=None,
    mailer=None,
    *,
    sources=None,
):
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = settings or Settings()
    if settings.mobile_public:
        sources = APP_SOURCES
    if migrate_on_start is None:
        migrate_on_start = settings.auto_migrate
    db = Database(
        settings.database_url, tls=settings.database_tls, ca_file=settings.database_ca_file
    )
    audio_proxy = proxy or AudioProxy(settings.network_timeout)
    service = MusicService(
        db,
        providers
        or ProviderManager(
            settings.provider_concurrency,
            settings.network_timeout,
            settings.provider_queue_size,
            sources,
        ),
        settings,
        probe or AudioProbe(audio_proxy, settings.full_audio_verify_concurrency),
        sources=sources,
    )
    mcp_transport = None

    @asynccontextmanager
    async def lifespan(app):
        if migrate_on_start:
            await asyncio.to_thread(migrate, settings.database_url)
        try:
            await db.check_time_schema()
            if settings.mobile_public:
                async with db.sessions() as session:
                    await session.execute(select(MobileAccount.user_key).limit(0))
                    await session.execute(select(MobileSession.id).limit(0))
                    await session.execute(select(MobileRegistration.email).limit(0))
            await service.start()
            async with AsyncExitStack() as resources:
                if mcp_transport is not None:
                    await resources.enter_async_context(
                        mcp_transport.router.lifespan_context(mcp_transport)
                    )
                yield
        finally:
            await service.close()
            await db.engine.dispose()

    app = FastAPI(
        title="听见 · 个人音乐空间",
        version="0.6.0",
        contact={"name": __author__, "url": "https://github.com/DataShare-duo/music"},
        openapi_url=None if settings.mobile_public else "/openapi.json",
        lifespan=lifespan,
    )
    app.state.db, app.state.service = db, service
    app.state.settings = settings
    app.state.personal = PersonalService(db)
    app.state.proxy = audio_proxy
    app.state.lyrics = LyricsService(service)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Range"],
        expose_headers=["Content-Range", "Accept-Ranges", "X-Audio-Version"],
    )
    app.add_middleware(AccessMiddleware, settings=settings)
    app.add_exception_handler(AppError, error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数无效，请检查输入",
                    "playback_id": request.path_params.get("playback_id"),
                }
            },
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": "http_error",
                    "message": str(exc.detail),
                    "playback_id": request.path_params.get("playback_id"),
                }
            },
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc):
        logging.getLogger(__name__).exception("Unhandled request error", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "服务内部错误，请稍后重试",
                    "playback_id": request.path_params.get("playback_id"),
                }
            },
        )

    if settings.mobile_public:
        app.state.mobile_auth = MobileAuth(
            db, mailer or MobileMailer(settings), settings.mail_code_secret.get_secret_value()
        )
        app.include_router(mobile_router)
        app.include_router(account_router)
        app.include_router(public_pages)
        app.include_router(web_playback_router)
        app.include_router(browser_playback, prefix="/api/web")
        app.include_router(router)
    else:
        app.include_router(router)
        app.include_router(native_router)

    from music.api.downloads import download_router

    catalog = None
    if settings.mobile_public or settings.mcp_enabled or settings.mcp_media_dir is not None:
        from music.agent.catalog import AgentCatalog

        catalog = AgentCatalog(service, settings.mcp_public_origin, settings.mcp_media_dir)
    app.include_router(download_router(service, audio_proxy, catalog))

    if settings.mcp_enabled:
        from music.agent.server import agent_transport
        from music.agent.web import agent_router

        mcp_transport = agent_transport(catalog, settings.mcp_widget_path)
        app.include_router(agent_router(catalog, service, audio_proxy))
        app.router.routes.append(
            Route("/mcp", mcp_transport, methods=["GET", "POST", "DELETE"], include_in_schema=False)
        )

    return app
