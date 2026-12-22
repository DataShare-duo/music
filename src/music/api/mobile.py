"""Public mobile control API and share previews."""

import re
from html import escape
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator

from music.api.native import playback_router
from music.api.routes import catalog_router
from music.core.errors import AppError
from music.mobile_auth import APP_ID, invalid_session

router = APIRouter(prefix="/api/mobile/v1")
router.include_router(catalog_router)
router.include_router(playback_router)
public_pages = APIRouter(include_in_schema=False)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
Source = Literal["kuwo", "netease", "kugou"]


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class Recovery(Login):
    recovery_code: str = Field(min_length=32, max_length=32, pattern=r"^[a-fA-F0-9]+$")


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    registration_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    code: str = Field(pattern=r"^[0-9]{6}$")


class Refresh(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class PersonalAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "profile.get", "profile.import", "mark.set", "history.sync", "avatar.get", "avatar.set"
    ]
    data: dict[str, Any] = Field(default_factory=dict)


def bearer(request: Request) -> str:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not TOKEN.fullmatch(value):
        raise invalid_session()
    return value


@router.post("/auth/register", status_code=202)
async def register(body: Login, request: Request):
    return await request.app.state.mobile_auth.register(
        body.email, body.password.get_secret_value()
    )


@router.post("/auth/verify", status_code=201)
async def verify(body: Verification, request: Request):
    return await request.app.state.mobile_auth.verify(
        body.email.lower(), body.registration_id, body.code
    )


@router.post("/auth/login")
async def login(body: Login, request: Request):
    return await request.app.state.mobile_auth.login(body.email, body.password.get_secret_value())


@router.post("/auth/recover")
async def recover(body: Recovery, request: Request):
    return await request.app.state.mobile_auth.recover(
        body.email, body.recovery_code, body.password.get_secret_value()
    )


@router.post("/auth/refresh")
async def refresh(body: Refresh, request: Request):
    return await request.app.state.mobile_auth.refresh(body.refresh_token)


@router.post("/auth/resume")
async def resume(body: Refresh, request: Request):
    return await request.app.state.mobile_auth.refresh(body.refresh_token, keep_refresh=True)


@router.post("/auth/revoke")
async def revoke(body: Refresh, request: Request):
    await request.app.state.mobile_auth.revoke(body.refresh_token)
    return {"ok": True}


@router.post("/auth/logout")
async def logout(request: Request):
    await request.app.state.mobile_auth.logout(bearer(request))
    return {"ok": True}


@router.get("/auth/me")
async def identity(request: Request):
    _, email = await request.app.state.mobile_auth.subject(bearer(request))
    return {"email": email}


@router.post("/personal")
async def personal(body: PersonalAction, request: Request):
    key, _ = await request.app.state.mobile_auth.subject(bearer(request))
    return await profile_for(body, request, key)


async def profile_for(body: PersonalAction, request: Request, key: str):
    if {"openid", "userId", "userKey"} & body.data.keys():
        raise AppError("invalid_identity", "个人空间由当前登录账号确定", 400)
    try:
        result = await request.app.state.personal.handle(body.action, body.data, key, APP_ID)
    except (TypeError, ValueError, OverflowError, AttributeError) as exc:
        raise AppError("invalid_input", "个人操作参数无效", 400) from exc
    result.pop("userKey", None)
    return {"ok": True, "data": result}


def preview(title: str, text: str, app_link: str) -> HTMLResponse:
    title, text, app_link = escape(title), escape(text), escape(app_link, quote=True)
    return HTMLResponse(
        f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta property="og:title" content="{title}"><meta property="og:description" content="{text}">
<title>{title} · 听见</title>
<style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#fbf8f3;
color:#302624;font:1rem system-ui,sans-serif}}
main{{width:min(28rem,85vw);padding-block:2rem}}h1{{font-size:2.4rem;line-height:1.12}}
a{{display:inline-block;background:#963f26;color:#fff;padding:.8rem 1.1rem;
border-radius:1.5rem;text-decoration:none}}footer{{margin-top:2rem;color:#645551}}
</style>
<main><p>听见 · 音乐空间</p><h1>{title}</h1><p>{text}</p>
<a href="{app_link}">在听见 App 打开</a><footer>DataShare</footer></main></html>""",
        headers={
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
            )
        },
    )


@public_pages.get("/", response_class=HTMLResponse)
async def website():
    return preview("听见音乐", "发现音乐、搜索歌曲，打开你的个人音乐空间", "tingjian://home")


@public_pages.get("/song", response_class=HTMLResponse)
async def shared_song(
    s: Source,
    t: str = Query(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$"),
    q: str = Query(default="", max_length=100),
    a: str = Query(default="", max_length=200),
):
    params = urlencode({"s": s, "t": t, "q": q, "a": a})
    return preview(
        q.strip() or "与你分享一首歌", a.strip() or "打开 App 验证歌曲", "tingjian://song?" + params
    )


@public_pages.get("/.well-known/assetlinks.json")
async def assetlinks(request: Request):
    fingerprint = request.app.state.settings.android_cert_sha256
    if not fingerprint:
        raise AppError("association_unavailable", "应用关联尚未配置", 404)
    return [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": APP_ID,
                "sha256_cert_fingerprints": [fingerprint.upper()],
            },
        }
    ]
