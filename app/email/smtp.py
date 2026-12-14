"""Gmail SMTP sender using an App Password (no OAuth, no expiring refresh token)."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage


class EmailError(RuntimeError):
    """Raised when the daily email cannot be delivered."""


class SmtpSender:
    host = "smtp.gmail.com"
    port = 465

    def __init__(self, *, user: str | None, app_password: str | None, recipient: str | None) -> None:
        self._user = user
        self._password = (app_password or "").replace(" ", "")  # Google shows it in 4-char groups
        self._recipient = recipient or user

    @property
    def is_configured(self) -> bool:
        return bool(self._user and self._password and self._recipient)

    def send_html(self, *, subject: str, html: str, message_id: str) -> str:
        if not self.is_configured:
            raise EmailError("Email is not configured. Set GMAIL_USER, GMAIL_APP_PASSWORD and optionally GMAIL_RECIPIENT.")
        message = EmailMessage()
        message["From"] = self._user
        message["To"] = self._recipient
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message.set_content("Your email client does not support HTML. Please view this message in Gmail.")
        message.add_alternative(html, subtype="html")
        try:
            with smtplib.SMTP_SSL(self.host, self.port, context=ssl.create_default_context(), timeout=45) as server:
                server.login(self._user, self._password)
                server.send_message(message)
        except smtplib.SMTPAuthenticationError as error:
            raise EmailError("Gmail rejected the login. Check GMAIL_USER and that GMAIL_APP_PASSWORD is a valid App Password.") from error
        except (smtplib.SMTPException, OSError) as error:
            raise EmailError(f"Could not send the daily email via Gmail SMTP ({type(error).__name__}).") from error
        return message_id
