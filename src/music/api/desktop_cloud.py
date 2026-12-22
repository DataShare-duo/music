"""Bridge desktop account requests over TLS to the same service used by Web and mobile."""

from typing import Literal

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response

from music.core.errors import AppError

router = APIRouter(prefix="/api/mobile/v1", include_in_schema=False)
ORIGIN = "https://music-share.bot.cd/api/mobile/v1"
AuthAction = Literal["register", "verify", "login", "recover", "refresh", "logout"]


async def relay(request: Request, path: str) -> Response:
    origin = request.headers.get("origin")
    if origin is not None and origin != str(request.base_url).rstrip("/"):
        raise AppError("cross_site_request", "不接受跨站个人操作", 403)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if authorization := request.headers.get("authorization"):
        headers["Authorization"] = authorization
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
            result = await client.request(
                request.method, ORIGIN + path, headers=headers, content=await request.body()
            )
    except httpx.RequestError:
        raise AppError("cloud_unavailable", "无法连接云端个人空间，请稍后重试", 503) from None
    if result.is_redirect:
        raise AppError("cloud_unavailable", "云端个人空间地址异常", 502)
    reply_headers = {}
    if retry := result.headers.get("retry-after"):
        reply_headers["Retry-After"] = retry
    return Response(
        content=result.content,
        media_type="application/json",
        status_code=result.status_code,
        headers=reply_headers,
    )


@router.post("/auth/{action}")
async def account(action: AuthAction, request: Request):
    return await relay(request, "/auth/" + action)


@router.post("/personal")
async def personal(request: Request):
    return await relay(request, "/personal")
