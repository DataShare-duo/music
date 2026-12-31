from html import escape
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, HTMLResponse

from music.agent.catalog import (
    AgentCatalog,
    AgentRecommendation,
    AgentResults,
    AgentSong,
    CatalogPage,
    ExtraKeywords,
    Keyword,
    Limit,
    Page,
    Preference,
    RecommendationFilters,
    SearchSource,
    Source,
    TrackID,
    TrackKey,
)
from music.core.errors import AppError
from music.core.streaming import stream_resolved
from music.providers import HTTPS_ONLY_SOURCES

LISTEN_STYLE = """
    :root{color-scheme:light;color:#254336;background:#f1f5ef;font-family:Inter,"Microsoft YaHei",sans-serif}
    body{margin:0;padding:0 1.25rem;display:grid;min-height:100vh;place-items:center}
    main{box-sizing:border-box;width:min(100%,36rem);padding:clamp(1.35rem,5vw,3rem);background:#fff;
      border:1px solid #dce7dd;border-radius:1.4rem;box-shadow:0 16px 48px #234f2b13}
    a{color:#2b6043;text-underline-offset:.2em}h1{font-size:clamp(1.6rem,6vw,2.5rem);line-height:1.18;
      margin:1.5rem 0 .45rem;overflow-wrap:anywhere}
    p{color:#526a5b;line-height:1.6;margin:.6rem 0;overflow-wrap:anywhere}
    audio{width:100%;margin:1.25rem 0 .4rem}small{color:#526a5b}
"""


def agent_router(catalog: AgentCatalog, service, proxy) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/api/agent/catalog", response_model=CatalogPage)
    async def list_catalog(query: Preference = "", source: SearchSource = "all", page: Page = 1):
        return await catalog.catalog_page(query, source, page)

    @router.get("/api/agent/search", response_model=AgentResults)
    async def search(
        query: Keyword,
        source: SearchSource = "all",
        page: Page = 1,
        include_unverified: bool = False,
    ):
        return await catalog.search(query, source, page, include_unverified=include_unverified)

    @router.get("/api/agent/recommend", response_model=AgentRecommendation)
    async def recommend(
        scene: Preference = "",
        genre: Preference = "",
        artist: Preference = "",
        limit: Limit = 10,
        extra_keywords: Annotated[ExtraKeywords | None, Query()] = None,
    ):
        filters = RecommendationFilters(scene=scene, genre=genre, artist=artist, limit=limit)
        return await catalog.recommend(filters, extra_keywords)

    @router.get("/api/agent/track", response_model=AgentSong)
    async def track(s: Source, t: TrackID):
        song, _ = await catalog.track(TrackKey(source=s, source_track_id=t))
        if not song:
            raise AppError("song_not_found", "这首歌曲暂未找到", 404)
        return song

    @router.get("/listen", response_class=HTMLResponse)
    async def listen(s: Source, t: TrackID):
        song, audio = await catalog.track(TrackKey(source=s, source_track_id=t))
        if song:
            title = escape(song.title)
            details = f"<p>{escape(song.artist)} · {escape(song.source_name)}</p>"
        else:
            title, details = "这首歌曲暂未找到", ""
        if audio:
            caption = escape(f"{audio.entry.rights} · {audio.entry.credit}")
            body = (
                f'<audio controls preload="none" src="/mcp-media/{s}/{t}" '
                f'aria-label="播放 {title}"></audio><p><small>{caption}</small></p>'
            )
            if audio.entry.downloadable:
                body += f'<p><a href="/api/song-downloads/{s}/{t}" download>下载录音</a></p>'
        elif song and song.playback == "available":
            body = (
                f'<audio controls preload="none" src="/mcp-media/{s}/{t}" '
                f'aria-label="播放 {title}"></audio>'
            )
        else:
            body = '<p role="status">当前暂无网页试听</p>'
        return HTMLResponse(
            f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · 听见</title><style>{LISTEN_STYLE}</style></head>
<body><main><a href="/">听见音乐</a><h1>{title}</h1>{details}{body}</main></body></html>""",
            status_code=200 if song else 404,
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                "media-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            },
        )

    @router.api_route("/mcp-media/{source}/{track_id}", methods=["GET", "HEAD"])
    async def media(source: Source, track_id: TrackID, request: Request):
        _, audio = await catalog.track(TrackKey(source=source, source_track_id=track_id))
        if audio:
            return FileResponse(
                audio.path,
                media_type=audio.media_type,
                headers={
                    "Cross-Origin-Resource-Policy": "cross-origin",
                    "Access-Control-Allow-Origin": "*",
                },
            )
        live = await catalog.live_stream(source, track_id)
        if not live:
            raise AppError("media_unavailable", "当前暂无网页试听", 404)
        play_source, resolved = live
        return await stream_resolved(
            proxy,
            resolved,
            request.headers.get("range"),
            https_only=play_source in HTTPS_ONLY_SOURCES,
            cors=True,
            head=request.method == "HEAD",
        )

    return router
