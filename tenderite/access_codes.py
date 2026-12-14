"""Daily emailed access codes for the Tenderite portal, delivered via Gmail API."""
import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, time, timedelta
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from config import TIME_ZONE, SESSION_PATH


class AccessCodeError(RuntimeError):
    """Raised when daily code generation or email delivery fails."""


CODE_FILE = Path(SESSION_PATH).parent / "portal_access_code.json"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 5
DEFAULT_RECIPIENTS = (
    "none2dip@gmail.com",
    "amadkadar@yahoo.com",
    "reelzak47@gmail.com",
)
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def _local_now():
    return datetime.now(ZoneInfo(TIME_ZONE))


def _pepper() -> bytes:
    value = os.getenv("ACCESS_CODE_PEPPER", "")
    if len(value) < 32:
        raise AccessCodeError("ACCESS_CODE_PEPPER must be set to a random value of at least 32 characters.")
    return value.encode("utf-8")


def _code_digest(code: str) -> str:
    return hmac.new(_pepper(), code.upper().encode("ascii"), hashlib.sha256).hexdigest()


def _recipients():
    raw = os.getenv("ACCESS_CODE_RECIPIENTS", ",".join(DEFAULT_RECIPIENTS))
    recipients = [item.strip() for item in raw.split(",") if item.strip()]
    if len(recipients) != 3:
        raise AccessCodeError("ACCESS_CODE_RECIPIENTS must contain exactly three email addresses.")
    return recipients


def _send_email(code: str, expires_at: datetime):
    """Send via Gmail API over HTTPS (port 443), compatible with Render Free."""
    sender = os.getenv("GMAIL_SENDER", "f1ft33n05@gmail.com").strip()
    client_id = os.getenv("GMAIL_CLIENT_ID", "").strip()
    client_secret = os.getenv("GMAIL_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("GMAIL_REFRESH_TOKEN", "").strip()
    if not all((client_id, client_secret, refresh_token)):
        raise AccessCodeError("GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET and GMAIL_REFRESH_TOKEN must be configured.")

    recipients = _recipients()
    message = EmailMessage()
    message["Subject"] = "Daily Access Code"
    message["From"] = sender
    message["To"] = recipients[0]
    if len(recipients) > 1:
        message["Bcc"] = ", ".join(recipients[1:])
    message.set_content(
        "Your daily access code is:\n\n"
        f"    {code}\n\n"
        f"This code expires at midnight ({TIME_ZONE}) on "
        f"{expires_at.strftime('%d %B %Y')}.\n\n"
        "Go to https://tenderite.onrender.com and enter this five-character code in the portal access window to access submitted tenders.\n\n"
        "Do not forward this email to unauthorised people. \n\n"
        "Regards,\n1505"
    )
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

    try:
        token_response = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
        token_response.raise_for_status()
        access_token = token_response.json().get("access_token")
        if not access_token:
            raise AccessCodeError("Google OAuth did not return an access token.")

        send_response = requests.post(
            GMAIL_SEND_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            json={"raw": raw_message},
            timeout=30,
        )
        send_response.raise_for_status()
    except AccessCodeError:
        raise
    except requests.RequestException as exc:
        detail = ""
        response = getattr(exc, "response", None)
        if response is not None:
            detail = f" Google returned HTTP {response.status_code}: {response.text[:500]}"
        raise AccessCodeError(f"Gmail API email delivery failed.{detail}") from exc
    except (ValueError, KeyError) as exc:
        raise AccessCodeError("Google OAuth returned an invalid response.") from exc


def _read_state():
    try:
        return json.loads(CODE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError):
        return None


def _write_state(state):
    CODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = CODE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    os.replace(temporary, CODE_FILE)


def generate_and_email_daily_code():
    """Send one code per Malawi calendar day; safe to call repeatedly."""
    now = _local_now()
    today = now.date().isoformat()
    current_state = _read_state()
    if current_state and current_state.get("date") == today and current_state.get("sent"):
        return {"status": "already_sent", "date": today}

    tomorrow = now.date() + timedelta(days=1)
    expires_at = datetime.combine(tomorrow, time.min, tzinfo=ZoneInfo(TIME_ZONE))
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))

    # Send before saving the digest: failed delivery does not activate an unknown code.
    _send_email(code, expires_at)
    _write_state({
        "date": today,
        "expires_at": expires_at.isoformat(),
        "code_hash": _code_digest(code),
        "sent": True,
    })
    return {"status": "sent", "date": today, "expires_at": expires_at.isoformat()}


def verify_daily_code(code: str) -> bool:
    if not isinstance(code, str):
        return False
    candidate = code.strip().upper()
    if len(candidate) != CODE_LENGTH or any(char not in CODE_ALPHABET for char in candidate):
        return False

    now = _local_now()
    state = _read_state()
    if not state or not state.get("sent") or state.get("date") != now.date().isoformat():
        return False
    try:
        expires_at = datetime.fromisoformat(state["expires_at"])
        if now >= expires_at:
            return False
        expected = state["code_hash"]
        actual = _code_digest(candidate)
    except (KeyError, TypeError, ValueError, AccessCodeError):
        return False
    return hmac.compare_digest(actual, expected)
