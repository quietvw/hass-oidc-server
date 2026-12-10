"""Email addresses and verification for OIDC users."""

import hashlib
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DEFAULT_EMAIL_SMTP_PORT, DEFAULT_EMAIL_SMTP_SECURITY, DOMAIN

EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
)
EMAIL_CODE_EXPIRY = 900
EMAIL_CODE_RESEND_DELAY = 60
EMAIL_CODE_MAX_ATTEMPTS = 5


def valid_email(value: Any) -> bool:
    """Return whether a value is a plausible, safe email address."""
    return (
        isinstance(value, str)
        and len(value) <= 254
        and EMAIL_PATTERN.fullmatch(value) is not None
    )


def email_for_user(hass: HomeAssistant, user_id: str) -> dict[str, Any] | None:
    """Return a user's verified email record, if they have one."""
    record = hass.data[DOMAIN].get("emails", {}).get(user_id)
    if record and record.get("verified"):
        return record
    return None


async def save_email_records(hass: HomeAssistant) -> None:
    """Persist linked email addresses and pending verification codes."""
    await hass.data[DOMAIN]["email_store"].async_save(
        {"emails": hass.data[DOMAIN].get("emails", {})}
    )


async def send_verification_email(hass: HomeAssistant, address: str, code: str) -> None:
    """Send a one-time verification code using the configured SMTP relay."""
    settings = hass.data[DOMAIN].get("email_smtp", {})
    message = EmailMessage()
    message["Subject"] = "Verify your Home Assistant email address"
    message["From"] = settings.get("sender", "")
    message["To"] = address
    message.set_content(
        f"Your Home Assistant email verification code is {code}. "
        f"It expires in {EMAIL_CODE_EXPIRY // 60} minutes."
    )
    await _send_email(hass, settings, message)


async def send_test_email(
    hass: HomeAssistant, settings: dict[str, Any] | None = None
) -> None:
    """Send a test message to the configured sender address."""
    if settings is None:
        settings = hass.data[DOMAIN].get("email_smtp", {})
    sender = settings.get("sender")
    if not settings.get("host") or not sender:
        raise ValueError("SMTP host and sender must be configured")

    message = EmailMessage()
    message["Subject"] = "Home Assistant SMTP test"
    message["From"] = sender
    message["To"] = sender
    message.set_content("This is a test message from your Home Assistant OIDC Provider.")
    await _send_email(hass, settings, message)


async def _send_email(
    hass: HomeAssistant, settings: dict[str, Any], message: EmailMessage
) -> None:
    """Send an email using the configured SMTP security mode."""
    host = settings.get("host")
    if not host or not settings.get("sender"):
        raise ValueError("SMTP host and sender must be configured")

    def send() -> None:
        security = settings.get("security", DEFAULT_EMAIL_SMTP_SECURITY)
        port = int(settings.get("port", DEFAULT_EMAIL_SMTP_PORT))
        if security == "tls":
            smtp = smtplib.SMTP_SSL(
                host,
                port,
                timeout=15,
                context=ssl.create_default_context(),
            )
        elif security in ("starttls", "none"):
            smtp = smtplib.SMTP(host, port, timeout=15)
        else:
            raise ValueError("Unsupported SMTP security mode")

        with smtp:
            if security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if settings.get("username"):
                smtp.login(settings["username"], settings.get("password", ""))
            smtp.send_message(message)

    await hass.async_add_executor_job(send)


def code_hash(code: str) -> str:
    """Hash a verification code before it is written to persistent storage."""
    return hashlib.sha256(code.encode()).hexdigest()


def new_verification_code() -> str:
    """Create a six-digit verification code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def secure_code_match(code: str, expected_hash: str) -> bool:
    """Compare a submitted code with its stored digest in constant time."""
    return isinstance(expected_hash, str) and secrets.compare_digest(
        code_hash(code), expected_hash
    )


def verification_expiry() -> float:
    """Return the expiration time for a newly issued verification code."""
    return time.time() + EMAIL_CODE_EXPIRY
