---
name: tingjian-music
description: 通过听见音乐搜索歌曲、按场景或歌手推荐可播放的曲目，并在对话内显示播放器卡片。适用于找歌、选歌和请求试听。
compatibility: 需要联网，支持远程 MCP 或通过公开网址读取结果
metadata:
  author: DataShare
  version: "1.0.4"
---

# 听见音乐

## 选择工具

- **推荐、挑歌或按场景选曲**时先调用听见的 `recommend_songs`，例如「适合工作时听的歌」传 `{"scene":"工作","limit":10}`。仅在用户有对应偏好时填写 `genre` 或 `artist`，默认最多返回 10 首已核验可播放的歌曲
- 首轮不足时，结果中的 `follow_up` 会带回原始条件。Agent 自行拟定 1 至 6 个相关的 `extra_keywords`，带上 `follow_up` 的参数再调用一次同一个工具。例如 `{"scene":"工作","limit":10,"extra_keywords":["钢琴","纯音乐","氛围音乐"]}`。后端会把两轮的曲目去重合并，保留首轮的顺序
- **查找具体歌曲或歌手**时调用 `search_songs`，把歌名或歌手作为 `query`。只有用户指定音源时才限制 `source`。仅当结果为 `pending` 且暂无曲目时，按 `retry_after_sec` 最多重试一次
- **把最终工具结果作为本次请求的结束条件。** `follow_up` 为空时直接交付播放器卡片，以实际返回的歌曲和数量为准。补选后仍不足或为零也直接结束。`show_player` 用于用户另行要求重新打开卡片或指定已有曲目组单
- 播放和打开听见网页由用户点击。纯文本客户端可展示实际返回的歌名、歌手及 `web_url`，搜索结果中 `playback` 为 `unavailable` 的曲目显示「暂无试听」

## 首次接入

1. 请求需要的听见工具已可用时，直接调用这项工具
2. 用户要求接入且服务尚未启用时，通过客户端添加 `tingjian-music`，地址为 `https://music-share.bot.cd/mcp`，使用 Streamable HTTP，免登录。有终端权限的 Codex 可执行 `codex mcp add tingjian-music --url https://music-share.bot.cd/mcp`
3. 服务已启用时，刷新当前客户端的服务列表。若这一轮仍缺少所需工具，请用户在新对话里发回同一个找歌或推荐请求。例如「用听见音乐的推荐歌曲功能找最多 10 首适合工作时听的可播放歌曲，把播放器显示在对话里」
4. 用户选择网页结果时，可用 HTTP 读取结果并把 `web_url` 交给用户点击。推荐读取 `https://music-share.bot.cd/api/agent/recommend`，可传 `scene`、`genre`、`artist` 和 `limit`。补选时可重复传入 `extra_keywords`。搜索读取 `https://music-share.bot.cd/api/agent/search`，用 `query` 传入关键词
