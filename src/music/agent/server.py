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
            "推荐、挑歌和按场景选曲直接调用一次 recommend_songs，"
            "例如工作时听的音乐用 scene=工作。查找具体歌曲或歌手才调用 search_songs。"
            "工具结果已附播放器卡片，交付实际返回的曲目和数量后结束。"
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
            "用户让听见推荐、挑歌或找适合某场景听的音乐时直接调用本工具一次。"
            "例如工作时听的歌曲传 scene=工作。默认最多返回 10 首已核验可播放的歌曲，并附播放器卡片。"
            "候选不足或为零时按实际数量交付，收到结果后结束。"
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
        return result(catalog.recommend(scene, genre, artist, limit))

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
