"""Build and send emails over SMTP (STARTTLS). Sending is always an explicit call."""

import os
import re
import smtplib
import sys
from email.message import EmailMessage
from email.utils import formataddr

from dotenv import load_dotenv

load_dotenv()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def is_valid_email(address):
    """Simple check that the address looks like name@domain.tld."""
    return bool(EMAIL_RE.match((address or "").strip()))


def build_email(to, subject, body_text, attachment_name=None, attachment_text=None):
    """Create an EmailMessage, optionally with a Markdown attachment."""
    from_name = os.getenv("EMAIL_FROM_NAME", "Teaching Assistant Bot")
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, os.getenv("SMTP_USER", "")))
    msg["To"] = to.strip()
    msg["Subject"] = subject
    msg.set_content(body_text)
    if attachment_name and attachment_text is not None:
        msg.add_attachment(attachment_text.encode("utf-8"), maintype="text",
                           subtype="markdown", filename=attachment_name)
    return msg


def send_email(msg):
    """Send msg via SMTP with STARTTLS. Returns (ok, error); never raises."""
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587"))
    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")

    if not user or not password:
        return False, "Email is not configured: SMTP_USER or SMTP_PASSWORD is missing in .env."
    if not is_valid_email(msg["To"]):
        return False, f"Invalid recipient address: {msg['To']}"

    try:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(user, password)
            smtp.send_message(msg)
        return True, None
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP login failed: check SMTP_USER/SMTP_PASSWORD (Gmail needs an App Password)."
    except (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected) as e:
        return False, f"Could not connect to SMTP server {host}:{port}: {type(e).__name__}"
    except smtplib.SMTPException as e:  # e.g. recipient refused (checked before OSError, its parent)
        return False, f"Sending failed: {type(e).__name__}: {e}"[:200]
    except OSError as e:  # DNS failure, refused connection, timeout
        return False, f"Could not connect to SMTP server {host}:{port}: {type(e).__name__}"


if __name__ == "__main__":
    if len(sys.argv) < 2 or not is_valid_email(sys.argv[1]):
        sys.exit("Usage: python -m tools.email_sender you@example.com")

    msg = build_email(sys.argv[1], "Teaching Assistant Bot - test email",
                      "Hello! This is a test email from the teaching assistant bot.",
                      "test.md", "# Test package\n\n- item 1\n- item 2\n")
    print(f"To:      {msg['To']}\nSubject: {msg['Subject']}\n\n{msg.get_body().get_content()}")
    print("Attachment: test.md\n")

    if input("Send? (y/n) ").strip().lower() == "y":
        ok, err = send_email(msg)
        print("Sent!" if ok else f"Error: {err}")
    else:
        print("Not sent.")
