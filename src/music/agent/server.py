from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from mcp import types
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from music.agent.catalog import (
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
    lines = [
        f"{' '.join(song.title.split())} · {' '.join(song.artist.split())} · {song.source_name} "
        f"— [在听见中打开]({song.web_url})"
        for song in data.items
    ]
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
            "推荐、挑歌和按场景选曲先调用 recommend_songs，例如工作场景用 scene=工作。"
            "收到 follow_up 时，用其中的原始条件和自行拟定的 1 至 6 个相关 extra_keywords "
            "再调用一次 recommend_songs，直接交付合并结果中的播放器卡片和实际数量。"
            "follow_up 为空时直接交付并结束。查找具体歌曲或歌手才调用 search_songs。"
            "播放和打开网页由用户点击，纯文本客户端可展示听见链接。"
        ),
        website_url=catalog.origin,
    )

    @server.tool(
        title="搜索歌曲",
        description=(
            "按明确的歌名、歌手或关键词查找歌曲，结果已附播放器卡片和听见链接。"
            "按场景或曲风推荐歌曲请用 recommend_songs。"
        ),
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def search_songs(
        query: Keyword,
        source: SearchSource = "all",
        page: Page = 1,
    ) -> types.CallToolResult:
        return result(await catalog.search(query, source, page))

    @server.tool(
        title="推荐歌曲",
        description=(
            "按场景、曲风或歌手推荐已核验可播放的歌曲，默认最多 10 首。"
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
        return result(catalog.recommend(filters, extra_keywords))

    @server.tool(
        title="打开听见播放器",
        description="仅在用户明确要求重新打开或指定曲目组单时，用已有曲目 ID 显示播放器卡片。",
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def show_player(
        tracks: Annotated[list[TrackKey], Field(min_length=1, max_length=20)],
    ) -> types.CallToolResult:
        songs = await catalog.lookup(tracks)
        return result(AgentResults(items=songs, status="ready" if songs else "empty"))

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
