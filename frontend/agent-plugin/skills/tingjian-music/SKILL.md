---
name: tingjian-music
description: 通过听见音乐搜索歌曲、按场景或歌手推荐，并打开对话内播放器或听见的网页单曲页。适用于找歌、选歌和请求试听。
compatibility: 需要已连接 https://music-share.bot.cd/mcp 的远程 MCP 客户端
metadata:
  author: DataShare
  version: "1.0.0"
---

# 听见音乐

- 找歌时调用 `search_songs`，把歌名、歌手或关键词作为 `query`，只有用户指定音源时才限制 `source`
- 推荐时调用 `recommend_songs`，提取本次对话的 `scene`、`genre` 和 `artist`，默认 10 首。候选不足时只展示实际返回的曲目
- 展示实际返回的歌名、歌手和来源，用 `web_url` 作为「在听见打开」链接
- 用户请求试听或打开播放器时，把结果中的 `source` 和 `source_track_id` 作为 `tracks` 传给 `show_player`。播放器需要用户点击起播。客户端只显示文字时保留听见单曲链接
- `playback` 为 `unavailable` 的歌曲在听见单曲页显示试听状态
- `pending` 或 `partial` 时先展示已有结果，按 `retry_after_sec` 提示重试。再次调用仍在等待时把已有结果交给用户
