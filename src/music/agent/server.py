from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from mcp import types
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from music.agent.catalog import (
    NO_PLAYABLE_TRACKS,
    AgentCatalog,
    AgentRecommendation,
    AgentResults,
    ExtraKeywords,
    Keyword,
    Limit,
    Page,
    Preference,
    RecommendationFilters,
    SearchSource,
    TrackKey,
)

PLAYER_URI = "ui://tingjian/player.html"
PLAYER_META = {
    "ui": {"resourceUri": PLAYER_URI},
    "openai/outputTemplate": PLAYER_URI,
    "openai/ui": {"preferredModelDisplayMode": "inline"},
}
READ_ONLY = types.ToolAnnotations(readOnlyHint=True, openWorldHint=True)


def result(data: AgentResults) -> types.CallToolResult:
    lines = []
    for song in data.items:
        title = " ".join(song.title.split())
        artist = " ".join(song.artist.split())
        action = "暂无可播放音频"
        if song.playback == "available":
            action = f"[在听见中打开]({song.web_url})"
        elif song.playback == "catalog":
            action = f"仅曲目信息 · [在听见中查看]({song.web_url})"
        lines.append(f"{title} · {artist} · {song.source_name} — {action}")
    if data.message:
        lines.append(data.message)
    if isinstance(data, AgentRecommendation) and data.follow_up is not None:
        lines.append(
            "用 follow_up 中的原始条件，再提供 1 至 6 个相关 extra_keywords，"
            "调用一次 recommend_songs 获取合并后的曲目和播放器。"
        )
    if not lines:
        lines.append("暂无符合条件的歌曲")
    return types.CallToolResult(
        content=[types.TextContent(type="text", text="\n".join(lines))],
        structured_content=data.model_dump(mode="json"),
    )


def agent_transport(catalog: AgentCatalog, widget: Path):
    player_html = widget.read_text(encoding="utf-8")
    server = MCPServer(
        "tingjian-music",
        title="听见音乐",
        instructions=(
            "随机选歌或按场景、歌手挑歌时调用 recommend_songs。随机选 10 首只传 limit=10。"
            "例如想听某位歌手的 10 首歌，传入 artist=歌手名、limit=10。"
            "收到 follow_up 时，用其中的原始条件和自行拟定的 1 至 6 个相关 extra_keywords "
            "再调用一次 recommend_songs，直接交付合并结果中的播放器卡片和实际数量。"
            "follow_up 为空时交付实际数量并结束。查找具体歌曲时用 search_songs。"
            "用户明确要求浏览已验证曲库或查询收录数量时用 list_catalog。"
            "只统计 playback=available 的歌曲。随机选歌不足时直接返回可播放的实际数量。"
            "播放和打开网页由用户点击，纯文本客户端可展示听见链接。"
        ),
        website_url=catalog.origin,
    )

    @server.tool(
        title="搜索歌曲",
        description=(
            "按歌名或关键词查找已核验可播放的歌曲。按歌手挑若干首或按场景推荐用 recommend_songs。"
        ),
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def search_songs(
        query: Keyword,
        source: SearchSource = "all",
        page: Page = 1,
        include_unverified: Annotated[
            bool, Field(description="仅在用户明确要求查询曲目信息时启用，未核验条目仅用于文字展示")
        ] = False,
    ) -> types.CallToolResult:
        return result(
            await catalog.search(query, source, page, include_unverified=include_unverified)
        )

    @server.tool(
        title="推荐歌曲",
        description=(
            "只返回卡片和听见网页都有音频的歌曲。随机选 10 首只传 limit=10，省略场景、曲风和歌手。"
            "用户要找指定歌手的若干首歌并显示播放器时，传入 artist 和 limit。"
            "首轮只传原始条件，例如 scene=工作。结果有 follow_up 时，沿用其中的参数并提供 "
            "extra_keywords，再调用一次获得去重合并后的播放器。最终结果按实际数量交付。"
        ),
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def recommend_songs(
        scene: Preference = "",
        genre: Preference = "",
        artist: Preference = "",
        limit: Limit = 10,
        extra_keywords: Annotated[
            ExtraKeywords | None,
            Field(description="补选时使用的 1 至 6 个相关关键词，沿用 follow_up 中的原始条件"),
        ] = None,
    ) -> types.CallToolResult:
        filters = RecommendationFilters(scene=scene, genre=genre, artist=artist, limit=limit)
        return result(await catalog.recommend(filters, extra_keywords))

    @server.tool(
        title="打开听见播放器",
        description="重新打开或指定曲目组单时，用已有曲目 ID 显示播放器，只保留有可播放录音的歌曲。",
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def show_player(
        tracks: Annotated[list[TrackKey], Field(min_length=1, max_length=20)],
    ) -> types.CallToolResult:
        songs = await catalog.lookup(tracks)
        message = ""
        if not songs:
            message = NO_PLAYABLE_TRACKS
        elif len(songs) < len({track.key for track in tracks}):
            message = f"已选曲目中有 {len(songs)} 首可播放"
        return result(
            AgentResults(
                items=songs,
                status="ready" if songs else "empty",
                message=message,
            )
        )

    @server.tool(
        title="浏览听见曲库",
        description=(
            "仅用于浏览已验证曲目或查询收录数量，可按关键词和来源筛选，每页 20 首。"
            "total 是去重后的曲目数，playable_count 是播放器可播数。catalog 仅供查看详情。"
            "要听歌时使用 search_songs 或 recommend_songs。"
        ),
        annotations=READ_ONLY,
    )
    async def list_catalog(
        query: Preference = "",
        source: SearchSource = "all",
        page: Page = 1,
    ) -> types.CallToolResult:
        return result(await catalog.catalog_page(query, source, page))

    @server.resource(
        PLAYER_URI,
        name="tingjian-player",
        title="听见播放器",
        mime_type="text/html;profile=mcp-app",
        meta={
            "ui": {
                "prefersBorder": True,
                "csp": {"resourceDomains": [catalog.origin]},
            },
            "openai/widgetCSP": {"connect_domains": [], "resource_domains": [catalog.origin]},
            "openai/ui": {
                "availableDisplayModes": ["inline", "fullscreen"],
                "preferredDisplayMode": "inline",
            },
        },
    )
    def player() -> str:
        return player_html

    host = urlsplit(catalog.origin).netloc
    return server.streamable_http_app(
        json_response=True,
        stateless_http=True,
        max_request_body_size=16 * 1024,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[host],
            allowed_origins=[catalog.origin, "https://chatgpt.com"],
        ),
    )
