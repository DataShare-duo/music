"""SMTP transport for registration codes."""

import logging
import smtplib
import ssl
from email.message import EmailMessage

from anyio import CapacityLimiter, to_thread

from music.core.errors import AppError

logger = logging.getLogger(__name__)


class MobileMailer:
    def __init__(self, settings):
        self.settings = settings
        self.workers = CapacityLimiter(2)

    @property
    def ready(self) -> bool:
        return bool(self.settings.smtp_host and self.settings.smtp_from)

    async def send_code(self, destination: str, code: str):
        if not self.ready:
            raise AppError("mail_unavailable", "注册邮件服务尚未配置", 503)
        try:
            await to_thread.run_sync(lambda: self._send(destination, code), limiter=self.workers)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            logger.warning("Registration mail failed: %s", type(exc).__name__)
            raise AppError("mail_unavailable", "验证码发送失败，请稍后重试", 503) from None

    def _send(self, destination: str, code: str):
        settings = self.settings
        message = EmailMessage()
        message["From"] = settings.smtp_from
        message["To"] = destination
        message["Subject"] = "听见音乐注册验证码"
        message.set_content(f"你的注册验证码是 {code}，10 分钟内有效。\n\n听见音乐 · DataShare")
        context = ssl.create_default_context()
        if settings.smtp_security == "ssl":
            connection = smtplib.SMTP_SSL(
                settings.smtp_host, settings.smtp_port, timeout=10, context=context
            )
        else:
            connection = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
        with connection as smtp:
            if settings.smtp_security == "starttls":
                smtp.starttls(context=context)
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            smtp.send_message(message)
