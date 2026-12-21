# Windows 桌面版

## 启动和退出

- Windows 11 x64 上双击 `听见音乐.exe` 即可打开播放器，内置网页和后端，音源搜索与在线播放仍需要网络
- 点击窗口最小化按钮后，播放器进入系统托盘并继续播放，双击托盘图标或选择「打开听见音乐」即可恢复
- 点击窗口关闭按钮或托盘菜单的「退出」会结束播放和本地服务
- 曲库保存在 `%LOCALAPPDATA%\DataShare\Music\music.db`，首次启动自动建库，启动与运行日志位于同目录的 `desktop.log`
- Windows 需要安装 Microsoft Edge WebView2 Runtime，缺少时按系统弹窗提示安装后重试

## 构建

在项目根目录运行以下命令，构建机需要 Windows x64、Python 3.13、uv 和 Node.js，首次构建会下载锁定的依赖

```powershell
.\scripts\build-desktop.ps1
```

产物为 `dist/听见音乐.exe`，脚本使用独立目录构建前端和 Python 打包环境，正在运行的 Web 开发服务可继续使用原有环境

### 既有曲库

迁入已在使用的 SQLite 曲库时，通过 SQLite 在线备份生成副本，校验副本后再放入桌面数据目录，避免覆盖已有桌面数据库。打包范围包括应用资源和迁移脚本
