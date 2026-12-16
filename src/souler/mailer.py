"""Gửi mail báo cáo qua Gmail (SMTP + App Password)."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from .config import Config


def send_mail(cfg: Config, subject: str, body: str) -> None:
    if not cfg.mail_ready:
        raise RuntimeError("Chưa cấu hình GMAIL_ADDRESS / GMAIL_APP_PASSWORD trong secrets.env")
    msg = EmailMessage()
    msg["From"] = f"Souler <{cfg.gmail_address}>"
    msg["To"] = cfg.mail_recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
        s.login(cfg.gmail_address, cfg.gmail_app_password)
        s.send_message(msg)
