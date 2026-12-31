# 听见音乐移动端和 Google Cloud

Web、Android、鸿蒙和 Windows 桌面版均可直接搜索和播放。四端可搜索酷我、网易云、酷狗、Audius 和 Free Music Archive，登录后使用同一个邮箱账号同步头像、收藏、喜欢、最近播放及搜索历史

## 构建与安装

| 客户端 | 构建环境 | 产物 |
| --- | --- | --- |
| Web | Node.js 22，使用仓库中的 npm 锁文件 | Google Cloud Compose 中的 Web 镜像 |
| Android | JDK 17、Android SDK API 36、仓库中的 Gradle Wrapper | Android 8.0 及以上的签名测试 APK |
| 鸿蒙 | DevEco Studio 6 或 HarmonyOS 命令行工具，项目目标 API 20 | 鸿蒙 5.0 及以上的未签名测试 HAP |
| Windows | Python 3.13、uv、Node.js 22、Windows x64 | `scripts/build-desktop.ps1` 生成的桌面 EXE |

Windows 上请从纯 ASCII 路径构建 Android，例如将 `android` 复制到 `C:\work\tingjian-android`，并把 `ANDROID_HOME` 指向纯 ASCII 路径下的 SDK

```powershell
cd android
.\gradlew.bat :app:assembleDebug
```

APK 位于 `android/app/build/outputs/apk/debug/app-debug.apk`。保管好本次使用的签名密钥，同包名的升级安装要求签名一致。两端默认连接 `music-share.bot.cd`，Android 调试构建可以通过 `-PmusicOrigin=https://域名` 切换 API

使用 HarmonyOS 命令行工具，从 `harmony` 目录构建未签名测试 HAP

```powershell
hvigorw.bat --mode module -p product=default -p module=entry@default -p buildMode=debug assembleHap --no-daemon
```

产物位于 `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`。真机安装需要与测试设备匹配的调试签名和 Provision。在 DevEco Studio 打开 `harmony`，登录华为开发者账号，连接测试设备，在 Signing Configs 配置调试签名后通过 IDE Run 安装。保管好本机签名配置、证书和密码

## Google Cloud

- 项目 `project-49226b3b-db45-43a2-a22`，实例 `music-share`，区域 `asia-southeast1-b`，使用 Ubuntu 24.04、`e2-medium` 和 30 GB 持久盘
- `music-share.bot.cd` 的 DNS A 记录指向实例的固定 IPv4，Web 入口为 `https://music-share.bot.cd/`，健康检查为 `GET /api/health`
- SSH 通过 Google Cloud IAP，VPC 防火墙仅向公网开放 TCP 80 和 443，MySQL 走 Compose 内网
- 用户、音源与曲库记录存储在实例的 MySQL 容器卷。FastAPI 使用单实例、单 worker 运行，推荐关键词来自根目录的 `.env.example`
- Caddy 使用 Google Public CA，注册 ACME 账号的 EAB 凭据保存在服务器 `.env`，证书和 ACME 账号保存在 `caddy_data` 卷

首次部署在服务器源码目录执行以下命令，`init-env.py` 仅在 `.env` 尚未创建时初始化随机密码

```sh
cd /opt/music-share/deploy/gcp
sudo python3 init-env.py
sudo docker compose build api caddy
sudo docker compose up -d --wait mysql
sudo docker compose --profile migration run --rm migrate
sudo docker compose up -d --wait api caddy
sudo docker compose ps
```

设置 `.env` 中的 `MUSIC_CA_KID`、`MUSIC_CA_HMAC`、`MUSIC_CA_EMAIL` 和 `MUSIC_CADDY_CONFIG=Caddyfile` 后重建 Caddy 容器，DNS 生效后即可申请 HTTPS 证书。待签发期间可使用 `Caddyfile.bootstrap` 检查健康状态

MySQL 运行账号只有 `SELECT`、`INSERT`、`UPDATE` 和 `DELETE` 权限，迁移账号供一次性的 `migrate` 容器使用。应用更新前备份数据库，迁移完成后检查健康状态及主要页面

仅更新 Web 时，可在 `.env` 中为 `MUSIC_WEB_IMAGE_TAG` 指定新的提交标签，再执行 `sudo docker compose build caddy` 和 `sudo docker compose up -d --no-deps --wait caddy`。Web 与 API 一起升级时，将两个标签设为同一提交，或移除 `MUSIC_WEB_IMAGE_TAG` 让 Web 沿用 `MUSIC_IMAGE_TAG`

## 邮箱验证

注册提交邮箱和密码后向该邮箱发送六位验证码，有效期 10 分钟。发送间隔至少 60 秒，最多可验证五次，验证成功后创建个人空间并显示恢复码。登录和重置密码均使用已验证邮箱

在服务器目录 `/opt/music-share/deploy/gcp/.env` 中配置发信服务，587 端口通常选择 `starttls`，465 端口选择 `ssl`

```dotenv
MUSIC_SMTP_HOST=smtp.example.com
MUSIC_SMTP_PORT=587
MUSIC_SMTP_SECURITY=starttls
MUSIC_SMTP_FROM=music@example.com
MUSIC_SMTP_USER=music@example.com
MUSIC_SMTP_PASSWORD=填写发信授权码
```

发件地址须由 SMTP 服务商授权。应用初始化生成的 `MUSIC_MAIL_CODE_SECRET` 用于校验验证码。配置后执行 `sudo docker compose up -d --force-recreate api`，再用测试邮箱完成收信、验证和登录。访客搜索及播放独立于注册邮件服务

## 登录保持

四端默认保持登录，正常关闭或短时断网后可恢复，约 30 天未使用需再次登录。重置密码会撤销该账号所有旧会话

Web 使用 HTTPS 下的 `HttpOnly` Cookie，Windows 使用当前用户的 DPAPI，Android 使用 Android Keystore 加密后的应用私有存储，鸿蒙使用 Asset Store Kit。联网时退出登录会撤销当前设备的会话，Web 离线退出会在恢复网络后补办，桌面和移动端离线退出会清除本机凭据

Windows 和 Web 升级后需登录一次，Android 和鸿蒙已有的有效会话可继续使用。测试时请完全关闭浏览器或退出应用进程，再重开并检查个人空间，同样检查断网重开、重新联网和主动退出后的状态

## 音源可用性

Android 和鸿蒙使用设备网络搜索酷我、网易云和酷狗，并从云端补充 Audius 和 Free Music Archive。Windows 通过本机服务搜索五个音源并取流。Android 和鸿蒙点播时由云端按平台歌曲 ID 获取直连地址

网页只有一个搜索入口。普通浏览器从用户网络直搜酷我和酷狗，两家的公开回调各自在独立的沙箱页面中运行，云端补充网易云、Audius、Free Music Archive 和直搜失败的音源

Audius 从平台官方搜索接口取曲目，播放时确认该曲目允许公开点播。Free Music Archive 记录原始曲目页，播放时核对平台 ID，并从该页读取公开播放入口。两个来源都按原曲时长验证 HTTPS 音频，首页推荐继续使用现有曲库

点播浏览器直搜的歌曲时，服务器优先按音源和平台歌曲 ID 查找。云端曲库缺少对应 ID 时，只有歌名、歌手、版本和时长均匹配的同一录音才会进入播放验证。浏览器提交的曲目信息只用作检索提示，服务端根据音源返回的元数据核对实际音频时长，并拒绝错曲和短音频

播放器显示实际播放来源，保留用户选中歌曲的原始来源和平台 ID 用于分享与收藏。实际起播后按会话计数，链接失效时同源最多刷新一次。未取得完整录音时，搜索结果仍可查看和重试

## 歌曲下载

Web、Android 和鸿蒙在发现、搜索、个人曲目列表及播放器提供下载按钮，首页可从「可下载录音」直接挑选。可下载文件保留原格式，Android 和鸿蒙通过系统文件保存界面选择位置。匹配不到已开放下载的录音时，页面提示「这首歌暂无可下载文件」

将可供下载的录音加入服务器媒体目录，在 `manifest.json` 的对应条目设置 `"downloadable": true`。部署验证可先使用已收录的 1909 年公版录音。Windows 的下载入口直接读取所选本地曲库

## 验收

- 运行 `uv run pytest -q`、`npm --prefix frontend test` 及 `npm --prefix frontend run build -- --mode public`
- 检查 TLS、`/api/health`、五音源搜索、直连音频会话、`/song` 的分享预览和匿名 Web 播放
- 部署到 Google Cloud 后，用正式域名检查聚合、翻页、同录音匹配和点播，可分别用 `ambient` 和 `Kevin MacLeod` 测试 Audius 及 Free Music Archive。确认播放器获得完整时长、时间轴前进且实际起播才发送 `started`
- 使用已连接的 Android 与鸿蒙真机验证系统媒体控制、锁屏跨曲、上下划和同步歌词，并用同一个已验证邮箱在两个设备上检查收藏和历史同步
- Android 域名关联需要从包签名提取 SHA-256 指纹，将冒号分隔的指纹设置为 `MUSIC_ANDROID_CERT_SHA256`。鸿蒙可通过分享预览页的「在听见 App 打开」进入单曲落地页
