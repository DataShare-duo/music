"""Keep the desktop cloud session in the current Windows user's local profile."""

import asyncio
import ctypes
import secrets
from ctypes import wintypes
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from music.api.mobile import TOKEN
from music.api.web_account import ACCOUNT_PREFIX, COOKIE_NAME, require_same_origin
from music.core.errors import AppError

CLOUD = "https://music-share.bot.cd"
AuthAction = Literal["register", "verify", "login", "recover", "logout"]


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def dpapi(data: bytes, *, protect: bool) -> bytes:
    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = DataBlob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    transform = library.CryptProtectData if protect else library.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN, using the default current-user scope.
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class DesktopCredentials:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> str | None:
        try:
            blob = self.path.read_bytes()
            token = dpapi(blob, protect=False).decode("ascii")
            if TOKEN.fullmatch(token):
                return token
            raise ValueError("invalid session format")
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise AppError("credential_store", "无法读取桌面登录，请退出后重新登录", 503) from error

    def save(self, token: str | None):
        try:
            if token is None:
                self.path.unlink(missing_ok=True)
                return
            encrypted = dpapi(token.encode("ascii"), protect=True)
            staging = self.path.with_suffix(".tmp")
            try:
                staging.write_bytes(encrypted)
                staging.replace(self.path)
            finally:
                staging.unlink(missing_ok=True)
        except OSError as error:
            raise AppError("credential_store", "无法更新桌面登录，请检查本机存储", 503) from error


async def cloud_request(method: str, path: str, body: bytes, token: str | None):
    headers = {"Content-Type": "application/json", "Accept": "application/json", "Origin": CLOUD}
    if token:
        headers["Cookie"] = f"{COOKIE_NAME}={token}"
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            response = await client.request(
                method, CLOUD + ACCOUNT_PREFIX + path, headers=headers, content=body
            )
    except httpx.RequestError:
        raise AppError("cloud_unavailable", "无法连接云端个人空间，请稍后重试", 503) from None
    if response.is_redirect:
        raise AppError("cloud_unavailable", "云端个人空间地址异常", 502)
    return response


class DesktopAccount:
    def __init__(self, path: Path):
        self.credentials = DesktopCredentials(path)
        self.key = secrets.token_urlsafe(32)
        self.lock = asyncio.Lock()

    async def relay(self, request: Request, path: str):
        async with self.lock:
            try:
                token = self.credentials.load()
            except AppError:
                if path != "/auth/logout":
                    raise
                self.credentials.save(None)
                return JSONResponse({"ok": True, "revoked": False})

            if path == "/auth/session" and token is None:
                return JSONResponse({"email": None})
            if path == "/auth/logout":
                self.credentials.save(None)
                return JSONResponse({"ok": True, "revoked": await self.revoke(token)})

            result = await cloud_request(request.method, path, await request.body(), token)
            if result.is_success:
                session = result.cookies.get(COOKIE_NAME)
                if session is not None and session != token:
                    self.credentials.save(session or None)
                elif token and path == "/auth/session" and result.json()["email"] is None:
                    self.credentials.save(None)
            retry = result.headers.get("retry-after")
            return Response(
                content=result.content,
                media_type="application/json",
                status_code=result.status_code,
                headers={"Retry-After": retry} if retry else None,
            )

    async def revoke(self, token: str | None) -> bool:
        if token is None:
            return True
        try:
            result = await cloud_request("POST", "/auth/logout", b"{}", token)
            return result.is_success
        except AppError:
            return False


def require_desktop(request: Request):
    require_same_origin(request)
    key = request.headers.get("x-tingjian-desktop-key", "")
    if not TOKEN.fullmatch(key) or not secrets.compare_digest(
        key, request.app.state.desktop_account.key
    ):
        raise AppError("desktop_only", "请从桌面客户端打开个人空间", 403)


router = APIRouter(
    prefix=ACCOUNT_PREFIX, dependencies=[Depends(require_desktop)], include_in_schema=False
)


@router.get("/auth/session")
async def current_session(request: Request):
    return await request.app.state.desktop_account.relay(request, "/auth/session")


@router.post("/auth/{action}")
async def account(action: AuthAction, request: Request):
    return await request.app.state.desktop_account.relay(request, "/auth/" + action)


@router.post("/personal")
async def personal(request: Request):
    return await request.app.state.desktop_account.relay(request, "/personal")
