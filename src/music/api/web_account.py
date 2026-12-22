"""Same-origin account API with a browser-managed, persistent device session."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import EmailStr

from music.api.mobile import TOKEN, Login, PersonalAction, Recovery, Verification, profile_for
from music.core.errors import AppError
from music.mobile_auth import REFRESH_SECONDS, invalid_session

ACCOUNT_PREFIX = "/api/account"
COOKIE_NAME = "__Host-tingjian_session"


class AccountAction(PersonalAction):
    email: EmailStr


def require_same_origin(request: Request):
    origin = request.headers.get("origin")
    if (
        (origin is not None or request.method == "POST")
        and origin != str(request.base_url).rstrip("/")
    ) or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        raise AppError("cross_site_request", "不接受跨站个人操作", 403)


router = APIRouter(prefix=ACCOUNT_PREFIX, dependencies=[Depends(require_same_origin)])


def session_token(request: Request) -> str | None:
    token = request.cookies.get(COOKIE_NAME, "")
    return token if TOKEN.fullmatch(token) else None


def set_session(response: Response, token: str, max_age: int = REFRESH_SECONDS):
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def clear_session(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="strict")


async def establish(request: Request, response: Response, session):
    if previous := session_token(request):
        await request.app.state.mobile_auth.forget_remembered(previous)
    set_session(response, session["session_token"])
    return {key: session[key] for key in ("email", "recovery_code") if key in session}


async def subject(request: Request, response: Response, *, restore: bool = False):
    token = session_token(request)
    if token is None:
        raise invalid_session()
    key, email, max_age, renewed = await request.app.state.mobile_auth.remembered_subject(token)
    if renewed or restore:
        set_session(response, token, max_age)
    return key, email


@router.get("/auth/session")
async def current_session(request: Request, response: Response):
    try:
        _, email = await subject(request, response, restore=True)
    except AppError as error:
        if error.code != "invalid_session":
            raise
        if COOKIE_NAME in request.cookies:
            clear_session(response)
        email = None
    return {"email": email}


@router.post("/auth/register", status_code=202)
async def register(body: Login, request: Request):
    return await request.app.state.mobile_auth.register(
        body.email, body.password.get_secret_value()
    )


@router.post("/auth/verify", status_code=201)
async def verify(body: Verification, request: Request, response: Response):
    session = await request.app.state.mobile_auth.verify(
        body.email.lower(), body.registration_id, body.code, remembered=True
    )
    return await establish(request, response, session)


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response):
    session = await request.app.state.mobile_auth.login(
        body.email, body.password.get_secret_value(), remembered=True
    )
    return await establish(request, response, session)


@router.post("/auth/recover")
async def recover(body: Recovery, request: Request, response: Response):
    session = await request.app.state.mobile_auth.recover(
        body.email, body.recovery_code, body.password.get_secret_value(), remembered=True
    )
    return await establish(request, response, session)


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    if token := session_token(request):
        await request.app.state.mobile_auth.forget_remembered(token)
    clear_session(response)
    return {"ok": True}


@router.post("/personal")
async def personal(body: AccountAction, request: Request, response: Response):
    key, email = await subject(request, response)
    if body.email != email:
        raise AppError("account_changed", "当前登录账号已切换，请重新打开个人空间", 409)
    return await profile_for(body, request, key)
