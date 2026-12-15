import logging
import os
import smtplib
import ssl
from email.message import EmailMessage


logger = logging.getLogger(__name__)


def send_threat_notification(
    recipient: str,
    meter_id: str,
    meter_name: str,
    description: str,
    severity: str,
    is_demo: bool,
) -> tuple[str, str | None]:
    host = os.getenv("GRIDGUARD_SMTP_HOST")
    username = os.getenv("GRIDGUARD_SMTP_USERNAME")
    password = os.getenv("GRIDGUARD_SMTP_PASSWORD")
    sender = os.getenv("GRIDGUARD_SMTP_FROM") or username
    try:
        port = int(os.getenv("GRIDGUARD_SMTP_PORT", "587"))
    except ValueError:
        return "not_configured", "GRIDGUARD_SMTP_PORT must be a number."

    if not host or not sender or not username or not password:
        return "not_configured", "Configure the GridGuard SMTP environment variables to send email."

    message = EmailMessage()
    message["Subject"] = f"{'[DEMO] ' if is_demo else ''}GridGuard alert: {severity} threat on {meter_id}"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"GridGuard reported a {'demo ' if is_demo else ''}electricity threat.\n\n"
        f"Meter: {meter_name} ({meter_id})\n"
        f"Severity: {severity}\n"
        f"Details: {description}\n"
        "Review the meter in the GridGuard dashboard."
    )

    try:
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("Threat email delivery failed for meter %s", meter_id)
        return "failed", "SMTP delivery failed; check the backend log and SMTP configuration."
    return "sent", None
