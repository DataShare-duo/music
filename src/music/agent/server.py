from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from mcp import types
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from music.agent.catalog import (
    AgentCatalog,
    AgentResults,
    Keyword,
    Limit,
    Page,
    Preference,
    SearchSource,
    TrackKey,
)

PLAYER_URI = "ui://tingjian/player.html"
PLAYER_META = {"ui": {"resourceUri": PLAYER_URI}, "openai/outputTemplate": PLAYER_URI}
READ_ONLY = types.ToolAnnotations(readOnlyHint=True, openWorldHint=True)


def result(data: AgentResults) -> types.CallToolResult:
    lines = [
        f"{' '.join(song.title.split())} · {' '.join(song.artist.split())} · {song.source_name} "
        f"— [在听见打开]({song.web_url})"
        for song in data.items
    ]
    if data.message:
        lines.append(data.message)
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
            "搜索和推荐结果可直接显示为听见播放器卡片。"
            "文本客户端可使用结果里的听见网页链接，播放由用户点击开始。"
        ),
        website_url=catalog.origin,
    )

    @server.tool(
        title="搜索歌曲",
        description="按歌名、歌手或关键词搜索，返回播放器卡片数据和听见单曲链接。",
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
            "按当次对话的场景、曲风或歌手推荐，直接返回播放器卡片数据和听见单曲链接。"
            "默认 10 首，候选不足时返回实际数量。"
        ),
        annotations=READ_ONLY,
        meta=PLAYER_META,
    )
    async def recommend_songs(
        scene: Preference = "",
        genre: Preference = "",
        artist: Preference = "",
        limit: Limit = 10,
    ) -> types.CallToolResult:
        return result(await catalog.recommend(scene, genre, artist, limit))

    @server.tool(
        title="打开听见播放器",
        description="用搜索或推荐返回的曲目 ID 显示播放列表。用户点击后才播放，所有曲目都有听见网页入口。",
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
