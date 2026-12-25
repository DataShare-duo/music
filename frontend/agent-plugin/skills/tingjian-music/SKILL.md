---
name: tingjian-music
description: 通过听见音乐搜索歌曲、按场景或歌手推荐可播放的曲目，并在对话内显示播放器卡片。适用于找歌、选歌和请求试听。
compatibility: 需要联网，支持远程 MCP 或通过公开网址读取结果
metadata:
  author: DataShare
  version: "1.0.8"
---

# 听见音乐

## 选择工具

- **随机选歌**时调用 `recommend_songs`，例如「随机选 10 首歌」只传 `{"limit":10}`。工具会从可播放的录音中去重抽选，数量不足时直接交付实际结果
- **按歌手、曲风或场景挑选若干首歌并显示播放器**时，先调用听见的 `recommend_songs`。例如「找最多 10 首周杰伦的歌」传 `{"artist":"周杰伦","limit":10}`，「适合工作时听的歌」传 `{"scene":"工作","limit":10}`。只填写用户提出的偏好
- 首轮不足时，结果中的 `follow_up` 会带回原始条件。Agent 自行拟定 1 至 6 个相关的 `extra_keywords`，带上 `follow_up` 的参数再调用一次同一个工具。例如 `{"scene":"工作","limit":10,"extra_keywords":["钢琴","纯音乐","氛围音乐"]}`。后端会把两轮的曲目去重合并，保留首轮的顺序
- **查找具体歌曲**时调用 `search_songs`，默认只查已核验可播放的曲库。只有用户指定音源时才限制 `source`。用户明确要求查看曲目信息时才传 `include_unverified: true`，并把未核验曲目作为文字标记为「暂无可播放音频」
- **浏览已验证曲库或查询收录量**时调用 `list_catalog`，可传 `query`、`source` 和 `page`。按 `total` 报告匹配的曲目总数，按 `playable_count` 报告可播数。`playback=catalog` 的条目只展示曲目信息
- **把最终工具结果作为本次请求的结束条件。** `follow_up` 为空时直接交付播放器卡片，以实际返回的歌曲和数量为准。补选后仍不足或为零也直接结束。`show_player` 用于用户另行要求重新打开卡片或指定已有曲目组单
- 只将 `playback=available` 的曲目计入播放列表。播放和打开听见网页由用户点击，纯文本客户端可提供对应的 `web_url`。浏览器要求确认时可在听见首页点「继续播放」

## 首次接入

1. 请求需要的听见工具已可用时，直接处理原请求
2. 用户要求接入且服务尚未启用时，通过客户端添加 `tingjian-music`，地址为 `https://music-share.bot.cd/mcp`，使用 Streamable HTTP，免登录。有终端权限的 Codex 可执行 `codex mcp add tingjian-music --url https://music-share.bot.cd/mcp`
3. 添加完成后，在当前客户端重载 MCP 服务。工具出现后直接继续原请求。如果客户端要等下一条消息才加载工具，请用户在当前对话回复「继续」，然后按原请求执行
4. 用户选择网页结果时，可用 HTTP 读取结果并把 `web_url` 交给用户点击。推荐读取 `https://music-share.bot.cd/api/agent/recommend`，可传 `scene`、`genre`、`artist` 和 `limit`。补选时可重复传入 `extra_keywords`。搜索读取 `https://music-share.bot.cd/api/agent/search`，用 `query` 传入关键词
