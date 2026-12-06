"""Sends email (password reset links) when an SMTP server is configured in the environment."""
import smtplib
from email.message import EmailMessage

from . import config


def email_enabled():
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def send_mail(to, subject, body):
    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)
