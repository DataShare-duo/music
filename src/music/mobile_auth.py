"""Account credentials and device sessions for the music clients."""

import hashlib
import secrets
import time
from hmac import compare_digest
from hmac import digest as keyed_digest

from anyio import CapacityLimiter, to_thread
from sqlalchemy import delete, select, update

from music.core.errors import AppError
from music.core.locks import Locks
from music.db.models import MobileAccount, MobileRegistration, MobileSession, User

APP_ID = "com.datashare.music"
ACCESS_SECONDS = 15 * 60
REFRESH_SECONDS = 30 * 86400
REMEMBER_RENEW_SECONDS = 86400
CODE_SECONDS = 600


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def remembered_digest(token: str) -> str:
    return digest("remembered:" + token)


def invalid_credentials() -> AppError:
    return AppError("invalid_credentials", "邮箱、密码或恢复码有误", 401)


def invalid_session() -> AppError:
    return AppError("invalid_session", "登录已过期，请重新登录", 401)


class MobileAuth:
    def __init__(self, db, mailer, code_secret: str):
        self.db = db
        self.mailer = mailer
        self.code_secret = code_secret.encode()
        self.password_workers = CapacityLimiter(2)
        self.registration_locks = Locks()

    async def password_hash(self, password: str, encoded: str | None = None) -> str:
        # A fresh salt is used on password changes. Unknown accounts run the same KDF.
        salt = bytes.fromhex(encoded.split("$", 1)[0]) if encoded else secrets.token_bytes(16)
        value = await to_thread.run_sync(
            lambda: hashlib.scrypt(
                password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=160 * 1024**2
            ).hex(),
            limiter=self.password_workers,
        )
        return salt.hex() + "$" + value

    async def account(self, email: str):
        async with self.db.sessions() as db:
            return await db.scalar(select(MobileAccount).where(MobileAccount.email == email))

    def new_session(self, account, session_id: str | None = None, *, remembered: bool = False):
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = int(time.time())
        fields = {
            "access_hash": digest(access),
            "refresh_hash": remembered_digest(refresh) if remembered else digest(refresh),
            "access_until": 0 if remembered else now + ACCESS_SECONDS,
            "refresh_until": now + REFRESH_SECONDS,
        }
        values = {"email": account.email}
        if remembered:
            values["session_token"] = refresh
        else:
            values.update(access_token=access, refresh_token=refresh, expires_in=ACCESS_SECONDS)
        session = MobileSession(
            id=session_id or secrets.token_hex(16), user_key=account.user_key, **fields
        )
        return session, fields, values

    def code_hash(self, registration_id: str, code: str) -> str:
        return keyed_digest(self.code_secret, f"{registration_id}:{code}".encode(), "sha256").hex()

    async def register(self, email: str, password: str):
        if not self.mailer.ready or not self.code_secret:
            raise AppError("mail_unavailable", "注册邮件服务尚未配置", 503)
        async with self.registration_locks.get(email):
            if await self.account(email):
                raise AppError("email_taken", "该邮箱已注册", 409)
            now = int(time.time())
            registration_id = secrets.token_hex(16)
            code = f"{secrets.randbelow(1000000):06d}"
            async with self.db.sessions.begin() as db:
                await db.execute(
                    delete(MobileRegistration).where(MobileRegistration.expires_at <= now)
                )
                record = await db.get(MobileRegistration, email)
                if record and now - record.sent_at < 60:
                    raise AppError("verification_wait", "请等待 60 秒后再发送", 429)
                if not record:
                    record = MobileRegistration(email=email)
                    db.add(record)
                record.registration_id = registration_id
                record.password_hash = await self.password_hash(password)
                record.code_hash = self.code_hash(registration_id, code)
                record.expires_at = now + CODE_SECONDS
                record.sent_at = now
                record.attempts = 0
            try:
                await self.mailer.send_code(email, code)
            except AppError:
                async with self.db.sessions.begin() as db:
                    await db.execute(
                        delete(MobileRegistration).where(
                            MobileRegistration.email == email,
                            MobileRegistration.registration_id == registration_id,
                        )
                    )
                raise
        return {"email": email, "registration_id": registration_id, "expires_in": CODE_SECONDS}

    async def verify(
        self, email: str, registration_id: str, code: str, *, remembered: bool = False
    ):
        values = None
        async with self.registration_locks.get(email), self.db.sessions.begin() as db:
            record = await db.get(MobileRegistration, email, with_for_update=True)
            now = int(time.time())
            if not record or record.registration_id != registration_id or record.expires_at <= now:
                raise AppError("verification_expired", "验证码已过期，请重新发送", 400)
            if record.attempts >= 5:
                raise AppError("verification_attempts", "验证次数已用完，请重新发送", 429)
            if compare_digest(record.code_hash, self.code_hash(registration_id, code)):
                recovery = secrets.token_hex(16)
                key = secrets.token_hex(32)
                account = MobileAccount(
                    email=email,
                    user_key=key,
                    password_hash=record.password_hash,
                    recovery_hash=digest(recovery),
                )
                db.add(User(user_key=key, app_id=APP_ID))
                await db.flush()
                db.add(account)
                await db.flush()
                session, _, values = self.new_session(account, remembered=remembered)
                db.add(session)
                await db.delete(record)
            else:
                record.attempts += 1
        if values is None:
            raise AppError("verification_invalid", "验证码有误", 400)
        return {**values, "recovery_code": recovery}

    async def login(self, email: str, password: str, *, remembered: bool = False):
        snapshot = await self.account(email)
        expected = snapshot.password_hash if snapshot else "0" * 32 + "$" + "0" * 128
        computed = await self.password_hash(password, expected)
        if not compare_digest(computed, expected) or snapshot is None:
            raise invalid_credentials()
        async with self.db.sessions.begin() as db:
            account = await db.scalar(
                select(MobileAccount)
                .where(MobileAccount.user_key == snapshot.user_key)
                .with_for_update()
            )
            if account is None or account.password_hash != expected:
                raise invalid_credentials()
            await db.execute(
                delete(MobileSession).where(
                    MobileSession.user_key == account.user_key,
                    MobileSession.refresh_until <= int(time.time()),
                )
            )
            session, _, values = self.new_session(account, remembered=remembered)
            db.add(session)
        return values

    async def recover(
        self, email: str, recovery_code: str, password: str, *, remembered: bool = False
    ):
        current = digest(recovery_code.lower())
        snapshot = await self.account(email)
        if snapshot is None or not compare_digest(snapshot.recovery_hash, current):
            raise invalid_credentials()
        new_code = secrets.token_hex(16)
        password_hash = await self.password_hash(password)
        async with self.db.sessions.begin() as db:
            match = await db.execute(
                update(MobileAccount)
                .where(
                    MobileAccount.user_key == snapshot.user_key,
                    MobileAccount.recovery_hash == current,
                )
                .values(password_hash=password_hash, recovery_hash=digest(new_code))
            )
            if match.rowcount != 1:
                raise invalid_credentials()
            await db.execute(
                delete(MobileSession).where(MobileSession.user_key == snapshot.user_key)
            )
            session, _, values = self.new_session(snapshot, remembered=remembered)
            db.add(session)
        return {**values, "recovery_code": new_code}

    async def remembered_subject(self, token: str):
        now = int(time.time())
        credential = remembered_digest(token)
        async with self.db.sessions.begin() as db:
            row = (
                await db.execute(
                    select(MobileSession.user_key, MobileAccount.email, MobileSession.refresh_until)
                    .join(MobileAccount, MobileAccount.user_key == MobileSession.user_key)
                    .where(
                        MobileSession.refresh_hash == credential, MobileSession.refresh_until > now
                    )
                )
            ).one_or_none()
            if row is None:
                raise invalid_session()
            key, email, expiry = row
            new_expiry = now + REFRESH_SECONDS
            renewed = new_expiry - expiry >= REMEMBER_RENEW_SECONDS
            if renewed:
                await db.execute(
                    update(MobileSession)
                    .where(
                        MobileSession.refresh_hash == credential,
                        MobileSession.refresh_until > now,
                        MobileSession.refresh_until < new_expiry,
                    )
                    .values(refresh_until=new_expiry)
                )
        return key, email, (new_expiry if renewed else expiry) - now, renewed

    async def forget_remembered(self, token: str):
        async with self.db.sessions.begin() as db:
            await db.execute(
                delete(MobileSession).where(MobileSession.refresh_hash == remembered_digest(token))
            )

    async def refresh(self, refresh_token: str, *, keep_refresh: bool = False):
        current = digest(refresh_token)
        async with self.db.sessions.begin() as db:
            row = (
                await db.execute(
                    select(MobileSession, MobileAccount)
                    .join(MobileAccount, MobileAccount.user_key == MobileSession.user_key)
                    .where(
                        MobileSession.refresh_hash == current,
                        MobileSession.refresh_until > int(time.time()),
                    )
                )
            ).one_or_none()
            if row is None:
                raise invalid_session()
            session, account = row
            _, fields, values = self.new_session(account, session.id)
            if keep_refresh:
                # A retry can resume even when the previous response never reached the app.
                fields["refresh_hash"] = current
                values["refresh_token"] = refresh_token
            match = await db.execute(
                update(MobileSession)
                .where(MobileSession.id == session.id, MobileSession.refresh_hash == current)
                .values(**fields)
            )
            if match.rowcount != 1:
                raise invalid_session()
        return values

    async def subject(self, access_token: str):
        async with self.db.sessions() as db:
            row = (
                await db.execute(
                    select(MobileSession.user_key, MobileAccount.email)
                    .join(MobileAccount, MobileAccount.user_key == MobileSession.user_key)
                    .where(
                        MobileSession.access_hash == digest(access_token),
                        MobileSession.access_until > int(time.time()),
                    )
                )
            ).one_or_none()
        if row is None:
            raise invalid_session()
        return row

    async def logout(self, access_token: str):
        async with self.db.sessions.begin() as db:
            await db.execute(
                delete(MobileSession).where(MobileSession.access_hash == digest(access_token))
            )

    async def revoke(self, refresh_token: str):
        async with self.db.sessions.begin() as db:
            await db.execute(
                delete(MobileSession).where(MobileSession.refresh_hash == digest(refresh_token))
            )
