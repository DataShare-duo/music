# 听见音乐 Agent 接入

打开官网的「Agent 接入」页面 `https://music-share.bot.cd/agent`，点击「复制这句话」并发给 AI 助手

## 连接与试听

- 添加远程 MCP 服务，选择 Streamable HTTP，地址填写 `https://music-share.bot.cd/mcp`，听见服务支持免注册访客访问
- 从 `https://music-share.bot.cd/agents/tingjian-music.zip` 下载并解压插件包，从解压目录运行 `codex plugin marketplace add ./tingjian-music`，在桌面端的插件目录选择「DataShare 听见音乐」并安装。使用自定义 MCP 的 ChatGPT 工作区可在插件设置中登记远程地址，再从有权限的会话调用
- 随机选歌调用 `recommend_songs`，只传 `{"limit":10}`，从可播放的录音中去重抽选，数量不足时直接返回实际数量
- 按歌手或场景选曲时，Agent 先调用 `recommend_songs`。首轮数量不足时，同一工具接收 `follow_up` 中的原条件与 1 至 6 个相关 `extra_keywords`，后端合并去重后返回一次最终结果
- Agent 的 `search_songs` 默认只从核验通过的可播放曲库返回结果。明确查询曲目信息时可传 `include_unverified=true`，未核验条目仅用于文字展示
- 搜索与推荐默认在对话内返回播放器卡片，展开方式由客户端提供。首次添加连接后，在当前客户端重载 MCP 服务，工具可用时继续原请求。客户端在下一条消息才加载工具时，在原对话回复「继续」
- 播放器只接收 `playback=available` 的录音，点击「在听见中打开」后进入主页并尝试自动播放，浏览器要求手动确认时点首页的「继续播放」
- 用 `list_catalog` 或 `GET /api/agent/catalog` 浏览已验证曲库，可传 `query`、`source`、`page`，每页 20 首。`total` 和 `playable_count` 分别统计筛选去重后的全部曲目和可播曲目，已验证曲目都标记为 `playback=available`
- 网页接入说明位于 `/SKILL.md`。浏览型助手可通过 `GET /api/agent/search?query=关键词` 或 `GET /api/agent/recommend?scene=工作` 获取同样的曲目数据与听见单曲链接
- 搜索任意已验证歌曲并打开播放器即可核对点击起播、暂停和进度拖动，「星条旗永不落」仍可用于核对独立收录的公版录音

## 构建与部署

构建官方 MCP SDK 需要 Python 3.13 和项目锁文件，内嵌界面使用前端锁文件构建为独立 HTML

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build:mcp
npm.cmd --prefix frontend run build -- --mode public
uv sync --extra mcp --locked
```

本地运行 FastAPI 时，启用 `MUSIC_MCP_ENABLED=true`，并将 `MUSIC_MCP_PUBLIC_ORIGIN` 设置为访问 FastAPI 时使用的来源，例如 `http://127.0.0.1:8000`。GCP Compose 默认启用 MCP，关闭入口可将服务器 `.env` 的 `MUSIC_MCP_ENABLED` 设为 `false` 后重新创建 API 容器

在归档源码部署中，可用 `MUSIC_BUILD_CONTEXT` 让 Compose 从已经核对的发布源码目录重新构建 API 和 Web 镜像

GCP 将 `MUSIC_MCP_MEDIA_HOST_DIR` 只读挂载到 API，默认目录为 `/var/lib/music-share/mcp-media`。新增录音时先放好文件，再原子替换 `manifest.json`，下次请求会重新加载清单。清单写入中断时服务沿用上次成功加载的索引

发布 Web 镜像时，从新镜像提取 `/opt/tingjian/player.html` 到媒体目录的 `player.html`。在部署目录执行以下命令，其中 `$web_image` 是新构建的 Web 镜像，`$media_dir` 是媒体目录

```sh
docker run --rm --entrypoint cat "$web_image" /opt/tingjian/player.html > "$media_dir/player.html.new"
install -m 0644 "$media_dir/player.html.new" "$media_dir/player.html"
```

## 试听清单

曲库按请求读取主库，现有曲目和新验证通过的曲目自动收录，验证撤销后对应的主库记录退出索引。同一录音的多条来源记录按验证实际命中的平台和歌曲 ID 去重。MCP 与「发现音乐」一样，对验证通过的曲目实时解析播放地址并通过 `/mcp-media` 流式播放

Agent 与「发现音乐」共用主库的音源和验证条件，验证通过的曲目直接按命中的平台和歌曲 ID 实时解析播放。独立录音使用曲名、歌手、版本和时长匹配，同一录音在列表中只显示一次。默认搜索、推荐和重新打开歌单均在分页和计数前过滤缺失、损坏或尚未验证的曲目

在媒体目录放置 `manifest.json` 和经核验可公开播放的本地音频。清单是 JSON 数组，每条包含 `source`、`source_track_id`、`title`、`artist`、`duration`、`file`、`rights`、`credit` 和 `reference`，可加入 `album` 和 `tags`。将独立收录的试听文件设为 `source=library`，`duration` 使用秒，`reference` 记录授权依据。服务启动时核验音频格式及实际时长，推荐时使用 `tags` 匹配场景和曲风

可以提供文件下载的录音设置 `"downloadable": true`。Web 用户可以从匹配的歌曲行下载，移动端首页和 MCP 播放器也提供下载入口

1909 年公版示例的原录音由 Thomas Edison National Historical Park 保存，馆藏编号 EDIS-SRP-0194-20。数字文件和权利说明见 [馆藏录音页面](https://commons.wikimedia.org/wiki/File:Sousa%27s_band.stars_stripes_forever.EDIS-SRP-0194-20.ogg)

## 验收

- 用 MCP 客户端验证 `tools/list`、搜索卡片、默认推荐 10 首、补选一次并合并后的推荐卡片，以及限流
- 验证「在听见中打开」进入听见主页，底栏选中对应歌曲并尝试播放。浏览器阻止自动播放时，检查「继续播放」可起播
- 用 ChatGPT 桌面端的测试会话验收点击起播、暂停、拖动和网页回退，并核对浏览器里下载的 Skill 与插件包内一致
