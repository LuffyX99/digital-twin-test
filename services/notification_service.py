import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def send_alert_email(alert, recipients):
    host = os.getenv("SMTP_HOST")
    if not host:
        return "Not configured"
    addresses = sorted({
        item.get("email", "").strip()
        for item in recipients
        if item.get("email") and "@" in item["email"]
    })
    if not addresses:
        return "No recipient email addresses"

    message = EmailMessage()
    message["Subject"] = f"[{alert.get('severity', 'Info')}] {alert.get('problem_name', alert.get('alert_type', 'Campus notification'))}"
    message["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USERNAME", "smart-campus@localhost"))
    message["To"] = ", ".join(addresses)
    message.set_content(
        f"{alert.get('problem_name', alert.get('alert_type', 'Campus notification'))}\n"
        f"Location: {alert.get('building_name', 'Campus')} / {alert.get('room_name') or 'Building'}\n"
        f"Detected: {alert.get('detected_at', alert.get('created_at', ''))}\n"
        f"Source: {alert.get('data_source', 'Unknown')}\n"
        f"Details: {alert.get('description', alert.get('message', ''))}\n"
        f"Recommended action: {alert.get('recommended_action', 'Inspect the affected equipment.')}\n"
    )
    port = int(os.getenv("SMTP_PORT", "587"))
    timeout = float(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
    try:
        with smtplib.SMTP(host, port, timeout=timeout) as client:
            if os.getenv("SMTP_STARTTLS", "true").lower() == "true":
                client.starttls()
            username = os.getenv("SMTP_USERNAME")
            if username:
                client.login(username, os.getenv("SMTP_PASSWORD", ""))
            client.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("Unable to deliver campus alert email %s", alert.get("id"))
        return "Failed"
    return "Sent"
