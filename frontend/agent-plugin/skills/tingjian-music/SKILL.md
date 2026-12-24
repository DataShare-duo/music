---
name: tingjian-music
description: 通过听见音乐搜索歌曲、按场景或歌手推荐可播放的曲目，并在对话内显示播放器卡片。适用于找歌、选歌和请求试听。
compatibility: 需要联网，支持远程 MCP 或通过公开网址读取结果
metadata:
  author: DataShare
  version: "1.0.2"
---

# 听见音乐

## 首次接入

- 当前会话已提供听见的 `search_songs` 或 `recommend_songs` 时，直接调用对应工具
- 尚未启用且用户要求接入时，通过客户端添加远程服务 `tingjian-music`，地址为 `https://music-share.bot.cd/mcp`，传输方式为 Streamable HTTP，免登录。在有终端权限的 Codex 中可用 `codex mcp add tingjian-music --url https://music-share.bot.cd/mcp`
- 刚注册或已经启用，但当前轮还未加载听见工具时，先由客户端刷新 MCP 服务。工具仍未出现时，把需要重发的找歌或推荐请求整理成一句话交给用户，在新对话中直接发这句话。例如「用听见音乐推荐 10 首适合工作时听的可播放歌曲，在对话内显示播放器卡片」
- 用户选择网页结果，或客户端只支持纯文本且用户未要求对话内播放器时，可用 HTTP 读取结果并提供链接。推荐读取 `https://music-share.bot.cd/api/agent/recommend`，可带 `scene`、`genre`、`artist` 和 `limit`。搜索读取 `https://music-share.bot.cd/api/agent/search`，用 `query` 传入关键词

## 找歌与试听

- 找歌时调用 `search_songs`，把歌名、歌手或关键词作为 `query`，只有用户指定音源时才限制 `source`
- 推荐时调用一次 `recommend_songs`，提取本次对话的 `scene`、`genre` 和 `artist`，默认 10 首。服务端只返回已核验可播放的曲目，候选不足时说明实际数量
- **把工具结果作为本次请求的结束条件。** 搜索和推荐结果已经附带播放器卡片，显示由客户端处理。拿到结果后简短回复并结束。只有用户另行要求重新打开卡片或指定曲目组单时才调用 `show_player`
- 播放、浏览器和「在听见中打开」由用户点击触发。把 `web_url` 作为链接交给用户，只有用户明确要求实测时才继续核验或打开浏览器
- 纯文本客户端展示实际返回的歌名、歌手和听见链接。搜索结果中 `playback` 为 `unavailable` 的曲目显示「暂无试听」
- 仅当搜索结果为 `pending` 且暂无曲目时，按 `retry_after_sec` 最多重试一次。已有部分结果时直接交付
