# -*- mode: python ; coding: utf-8 -*-
from importlib.metadata import version
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

root = Path(SPECPATH).parent
icon = root / "packaging" / "music.ico"
data = [
    (str(root / "build" / "desktop" / "frontend-dist"), "frontend/dist"),
    (str(root / ".env.example"), "."),
    (str(root / "alembic.ini"), "."),
    (str(root / "THIRD_PARTY_LICENSE_MUSICDL.txt"), "."),
    (str(root / "migrations" / "env.py"), "migrations"),
    (str(root / "migrations" / "versions" / "*.py"), "migrations/versions"),
    (str(icon), "packaging"),
]
data += collect_data_files("musicdl") + collect_data_files("webview")
data += copy_metadata("musicdl") + copy_metadata("pywebview")

analysis = Analysis(
    [str(root / "src" / "music" / "desktop.py")],
    pathex=[str(root / "src")],
    binaries=collect_dynamic_libs("webview"),
    datas=data,
    hiddenimports=[
        "aiosqlite",
        "pystray._win32",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "sqlalchemy.dialects.sqlite.aiosqlite",
        "uvicorn.lifespan.on",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
        "musicdl.modules.sources.soda",
        "musicdl.modules.sources.netease",
        "musicdl.modules.sources.kuwo",
        "musicdl.modules.sources.qq",
        "musicdl.modules.sources.kugou",
    ],
)
archive = PYZ(analysis.pure)
package_version = version("music")
file_version = tuple(int(part) for part in package_version.split(".")) + (0,)
resource_version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=file_version, prodvers=file_version),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("CompanyName", "DataShare"),
                        StringStruct("FileDescription", "听见音乐"),
                        StringStruct("FileVersion", package_version),
                        StringStruct("OriginalFilename", "听见音乐.exe"),
                        StringStruct("ProductName", "听见音乐"),
                        StringStruct("ProductVersion", package_version),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)
exe = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="听见音乐",
    console=False,
    upx=False,
    icon=str(icon),
    version=resource_version,
)
