# 听见 · 个人在线音乐空间

**作者：DataShare**

一个基于 FastAPI 和 Vue 3 的轻量音乐播放器，支持发现歌曲、多源搜索和在线播放

## 1、用户界面与使用

### 客户端下载

Windows 和 Android 安装包见 [GitHub Release v0.4.0](https://github.com/DataShare-duo/music/releases/tag/v0.4.0)，鸿蒙原生端当前提供 v0.3.0 测试包

| 平台 | 安装包 | 使用条件 |
| ---- | ------ | -------- |
| Windows 11 x64 | [Windows v0.4.0 EXE](https://github.com/DataShare-duo/music/releases/download/v0.4.0/Tingjian-Windows-x64-v0.4.0.exe) | 需要 WebView2 Runtime |
| Android 8.0 及以上 | [Android v0.4.0 APK](https://github.com/DataShare-duo/music/releases/download/v0.4.0/Tingjian-Android-v0.4.0-test.apk) | 已签名测试包，也适用于支持 APK 的鸿蒙设备 |
| 鸿蒙 5 / 6 | [鸿蒙 v0.3.0 HAP](https://github.com/DataShare-duo/music/releases/download/v0.3.0/Tingjian-HarmonyOS-v0.3.0-unsigned.hap) | 未签名，需在 DevEco Studio 完成调试签名后安装 |

### Windows 桌面版 v0.4.0

- 支持在酷我、网易云、酷狗、Audius 和 Free Music Archive 搜索并播放歌曲，访客可直接使用
- 使用与 Web、Android 和鸿蒙共用的邮箱账号，同步头像、收藏、喜欢、最近播放和搜索历史
- 在「打开分享」下方可打开「客户端下载」，获取 Android 和鸿蒙安装包
- 登录后从托盘退出并重新打开，应用会恢复有效会话
- 从 v0.1.1 升级后，登录并在「我的音乐空间」选择「导入本机记录」，可合并旧版个人数据

[查看 v0.4.0 源码](https://github.com/DataShare-duo/music/tree/v0.4.0) · [构建与升级说明](docs/desktop.md) · [下载旧版 v0.1.1 预览包](https://github.com/DataShare-duo/music/releases/download/v0.1.1/Tingjian-Windows-x64-v0.1.1.exe)

在装有 WebView2 Runtime 的 Windows 11 x64 上双击 `听见音乐.exe` 启动，点击关闭或最小化会隐藏到系统托盘并继续播放。退出或升级前，请先在托盘菜单选择「退出」

### 网页版

![听见音乐系统首页：音乐推荐、歌曲来源与底部播放器](docs/images/homepage.png)

打开[听见音乐网页版](https://music-share.bot.cd/)即可搜索和播放，无需注册、登录或输入账号密码

| 页面或区域 | 使用方法                                                                  |
| ---------- | ------------------------------------------------------------------------- |
| 发现音乐   | 随机展示最多 100 首已验证可播放的歌曲，点击“换一批”刷新推荐，点击歌曲播放 |
| 搜索歌曲   | 输入歌名或歌手，按回车或点击“搜索”，同时检索酷我、网易云、酷狗、Audius 和 Free Music Archive |
| 底部播放器 | 支持播放、暂停、上一首、下一首、进度拖动和音量调整，并显示实际播放来源    |

搜索直接展示各平台返回的歌曲，点击歌曲时获取可播放的完整音源。首页推荐展示通过完整版验证的歌曲

服务繁忙时会限制搜索或播放连接，稍后重试即可，重复刷新和服务繁忙不会单独导致正常歌曲被隐藏

## 2、本地开发部署

需要 **Python 3.13、uv 和 Node.js 22.12+ / 24+**

先获取项目并安装后端依赖：

```powershell
git clone https://github.com/DataShare-duo/music.git
cd music
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

默认推荐关键词以 `.env.example` 中的 `MUSIC_KEYWORDS` 为准，如果希望后续跟随该文件更新，可删除本地 `.env` 中的同名覆盖项，其他配置保持不变

终端一，在项目根目录启动后端：

```powershell
uv run uvicorn music.app:app --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

终端二，启动前端：

```powershell
cd frontend
npm ci
npm run dev
```

浏览器直接访问 `http://127.0.0.1:5173`，无需先访问接口或完成认证

后续启动只需运行对应的启动命令，重新安装前端依赖前先停止正在运行的前端服务，不要将 `.env` 或数据库提交到 Git

---

仅供个人非商业使用，音乐适配依赖 [musicdl](https://github.com/CharlesPikachu/musicdl)，保留上游作者署名和 [许可证](THIRD_PARTY_LICENSE_MUSICDL.txt)，不绕过平台会员或访问限制
