import html
import logging
import re
import secrets
import threading
import os
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse, RedirectResponse

from config import (
    TIME_ZONE, DATABASE_PATH, DOWNLOAD_ROOT, LOG_PATH, SESSION_PATH,
)
from tenderite.database import Store
from tenderite.downloader import Downloader
from tenderite.dashboard_scraper import fetch_applications, DashboardAuthenticationError
from tenderite.session_manager import capture_session, TenderiteLoginError

from itsdangerous import BadSignature, URLSafeTimedSerializer
from tenderite.access_codes import (
    AccessCodeError, generate_and_email_daily_code, verify_daily_code,
)

app = FastAPI(title="Tenderite Document Portal")
ID_PATTERN = re.compile(r"^[0-9]+$")
SUPPORTED = {".pdf", ".doc", ".docx"}
SYNC_LOCK = threading.Lock()

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)



ACCESS_COOKIE = "tenderite_portal_access"
ACCESS_CODE_SECRET = os.getenv("PORTAL_CODE_SECRET", "")
CRON_SECRET = os.getenv("CRON_SECRET", "")
ACCESS_SERIALIZER = URLSafeTimedSerializer(
    ACCESS_CODE_SECRET or "configuration-required", salt="tenderite-portal-access-v1"
)
FAILED_ATTEMPTS = defaultdict(deque)
ATTEMPT_LOCK = threading.Lock()
CODE_JOB_LOCK = threading.Lock()


def has_portal_access(request: Request) -> bool:
    if not ACCESS_CODE_SECRET:
        return False
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        return False
    try:
        payload = ACCESS_SERIALIZER.loads(token, max_age=24 * 60 * 60)
        now = datetime.now(ZoneInfo(TIME_ZONE))
        if payload.get("date") != now.date().isoformat():
            return False
        return int(payload.get("expires_at", 0)) > int(now.timestamp())
    except (BadSignature, TypeError, ValueError):
        return False


def require_portal_access(request: Request):
    if not has_portal_access(request):
        raise HTTPException(status_code=401, detail="Access code required.")
    return True


def code_login_page(message=""):
    notice = f'<p class="notice">{html.escape(message)}</p>' if message else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tenderite Document Portal</title><style>
*{{box-sizing:border-box}}body{{font-family:Arial,sans-serif;background:#f4f6f8;margin:0;color:#17202a;min-height:100vh;display:grid;place-items:center;padding:20px}}
.backdrop{{position:fixed;inset:0;background:#0f172a99;display:grid;place-items:center;padding:20px}}
.modal{{width:100%;max-width:410px;background:#fff;border-radius:16px;padding:28px;box-shadow:0 20px 60px #0003}}
h1{{font-size:23px;margin:0 0 9px}}p{{color:#64748b;line-height:1.5}}label{{display:block;font-weight:600;margin:20px 0 8px}}
input{{width:100%;padding:15px;border:1px solid #cbd5e1;border-radius:9px;font-size:22px;letter-spacing:7px;text-align:center;text-transform:uppercase}}
button{{width:100%;margin-top:18px;padding:14px;border:0;border-radius:9px;background:#173f5f;color:white;font-size:16px;font-weight:600;cursor:pointer}}
.notice{{background:#fff4e5;padding:11px;border-radius:8px;color:#7d4e00;font-size:14px}}
small{{display:block;margin-top:17px;color:#718096;line-height:1.4;text-align:center}}
</style></head><body><div class="backdrop"><main class="modal">
<h1>Access the document portal</h1>
<p>Enter the five-character access code emailed to the authorised recipients.</p>
{notice}<form method="post" action="/verify-code" onsubmit="this.querySelector('button').disabled=true;this.querySelector('button').textContent='Verifying…'">
<label for="code">Daily access code</label>
<input id="code" name="code" type="text" minlength="5" maxlength="5" pattern="[A-Za-z0-9]{{5}}" autocomplete="one-time-code" autocapitalize="characters" required autofocus>
<button type="submit">Unlock portal</button></form>
<small>Codes are valid until midnight Malawi time.</small>
</main></div></body></html>"""


def login_page(message=""):
    notice = (
        f'<p class="notice">{html.escape(message)}</p>'
        if message else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect Tenderite</title>
<style>
*{{box-sizing:border-box}}
body{{font-family:Arial,sans-serif;background:#f4f6f8;
margin:0;min-height:100vh;display:grid;place-items:center;padding:20px}}
.card{{background:white;padding:28px;border-radius:14px;
width:100%;max-width:420px;box-shadow:0 3px 20px #0001}}
h1{{font-size:23px;color:#17202a}}
p{{color:#64748b;line-height:1.5}}
label{{display:block;margin:16px 0 7px;font-weight:600}}
input{{width:100%;padding:13px;border:1px solid #cbd5e1;
border-radius:8px;font-size:16px}}
button{{width:100%;margin-top:20px;padding:13px;
background:#173f5f;color:white;border:0;border-radius:8px;
font-size:16px;cursor:pointer}}
.notice{{background:#fff4e5;padding:11px;border-radius:8px;color:#7d4e00}}
</style>
</head>
<body>
<main class="card">
<h1>Connect Tenderite</h1>
<p>Enter your Tenderite account credentials to establish the document retrieval session.</p>
{notice}
<form method="post" action="/connect">
<label for="username">Tenderite username</label>
<input id="username" name="username" type="text" required autocomplete="username">

<label for="password">Tenderite password</label>
<input id="password" name="password" type="password" required autocomplete="current-password">

<button type="submit">Connect Tenderite</button>
</form>
</main>
</body>
</html>"""



def verify_origin(request: Request):
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Cross-site request rejected.")


def too_many_attempts(client_ip: str) -> bool:
    now = time.time()
    with ATTEMPT_LOCK:
        attempts = FAILED_ATTEMPTS[client_ip]
        while attempts and now - attempts[0] > 900:
            attempts.popleft()
        return len(attempts) >= 8


def record_failed_attempt(client_ip: str):
    with ATTEMPT_LOCK:
        FAILED_ATTEMPTS[client_ip].append(time.time())


def render_documents(records, sync_results):
    today = datetime.now(ZoneInfo(TIME_ZONE)).date().isoformat()
    due_today = [r for r in records if r["due_date"] == today]
    cards = []
    for record in due_today:
        order_id = str(record["order_id"])
        if not ID_PATTERN.fullmatch(order_id):
            continue
        folder = DOWNLOAD_ROOT / order_id
        files = []
        if folder.is_dir():
            for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                if path.is_file() and path.stat().st_size > 0 and path.suffix.lower() in SUPPORTED:
                    href = f"/download/{order_id}/{quote(path.name, safe='')}"
                    files.append(f'<li><a href="{href}">{html.escape(path.name)}</a></li>')
        result = sync_results.get(order_id, {})
        warning = ""
        if result.get("error") or result.get("status") == "download_errors":
            warning = f'<p class="warning">Sync issue: {html.escape(str(result.get("error") or "Some files could not be downloaded."))}</p>'
        if not files:
            files_html = '<p class="muted">No supported local documents are available yet.</p>'
        else:
            files_html = "<ul>" + "".join(files) + "</ul>"
        cards.append(f'''<section class="card"><h2>{html.escape(record.get('application') or 'Application')}</h2>
<p class="meta">Order ID: <strong>{order_id}</strong> · {html.escape(record.get('client') or '')}</p>
{warning}{files_html}</section>''')

    if not cards:
        content = '<section class="card"><p>No applications are due today.</p></section>'
    else:
        content = "".join(cards)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tenderite Document Portal</title><style>
*{{box-sizing:border-box}}body{{font-family:Arial,sans-serif;background:#f4f6f8;margin:0;padding:22px;color:#17202a}}
main{{max-width:900px;margin:auto}}header{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
h1{{font-size:25px}}.card{{background:white;border-radius:12px;padding:20px;margin:16px 0;box-shadow:0 3px 16px #17202a0c}}
h2{{font-size:19px;margin:0 0 8px}}.meta,.muted{{color:#64748b;font-size:14px}}li{{margin:10px 0;overflow-wrap:anywhere}}a{{color:#155e9a}}.warning{{background:#fff4e5;padding:10px;border-radius:7px;color:#7d4e00}}
button{{padding:9px 13px;border:1px solid #cbd5e1;border-radius:7px;background:white}}
</style></head><body><main><header><div><h1>Tenderite Document Portal</h1><p class="meta">Applications due {today} · Africa/Blantyre</p></div>
<form method="post" action="/disconnect"><button type="submit">Disconnect Tenderite</button></form><form method="post" action="/portal-logout"><button type="submit">Lock portal</button></form></header>
{content}</main></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    if not has_portal_access(request):
        return HTMLResponse(code_login_page(), status_code=200)
    if not SESSION_PATH.exists():
        return HTMLResponse(login_page())

    with SYNC_LOCK:
        try:
            records = fetch_applications(SESSION_PATH, headless=True)
        except DashboardAuthenticationError:
            return HTMLResponse(login_page("Your Tenderite session has expired. Please connect again."))
        except Exception as exc:
            logging.exception("Could not read Tenderite dashboard")
            return HTMLResponse(
                f"<h2>Could not read Tenderite dashboard</h2><p>{html.escape(str(exc))}</p>",
                status_code=502,
            )

        today = datetime.now(ZoneInfo(TIME_ZONE)).date().isoformat()
        due_today = [r for r in records if r["due_date"] == today]
        store = Store(DATABASE_PATH)
        downloader = Downloader(store)
        sync_results = {}
        for record in due_today:
            order_id = str(record["order_id"])
            if ID_PATTERN.fullmatch(order_id):
                result = downloader.process_order(order_id, record["due_date"])
                sync_results[order_id] = result
                logging.info("Order processing result: %s", result)

        return HTMLResponse(render_documents(records, sync_results))


@app.post("/connect")
def connect_tenderite(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    _: bool = Depends(require_portal_access),
):
    verify_origin(request)

    with SYNC_LOCK:
        try:
            capture_session(username, password, SESSION_PATH)
        except TenderiteLoginError as exc:
            return HTMLResponse(login_page(str(exc)), status_code=401)
        except Exception:
            logging.exception("Tenderite session capture failed")
            return HTMLResponse(
                login_page("Connection failed. Please try again or contact the administrator."),
                status_code=502,
            )
    return RedirectResponse(url="/", status_code=303)


@app.post("/disconnect")
def disconnect_tenderite(_: bool = Depends(require_portal_access)):
    with SYNC_LOCK:
        SESSION_PATH.unlink(missing_ok=True)
    return RedirectResponse(url="/", status_code=303)


@app.get("/download/{order_id}/{filename}")
def download_document(order_id: str, filename: str, _: bool = Depends(require_portal_access)):
    if not ID_PATTERN.fullmatch(order_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    if Path(filename).name != filename or Path(filename).suffix.lower() not in SUPPORTED:
        raise HTTPException(status_code=404, detail="Document not found.")

    root = DOWNLOAD_ROOT.resolve()
    target_dir = (DOWNLOAD_ROOT / order_id).resolve()
    target = (target_dir / filename).resolve()
    if target_dir.parent != root or target.parent != target_dir:
        raise HTTPException(status_code=404, detail="Document not found.")
    if not target.is_file() or target.stat().st_size <= 0:
        raise HTTPException(status_code=404, detail="Document not found.")
    return FileResponse(target, filename=target.name)



@app.post("/verify-code")
def verify_code(request: Request, code: str = Form(...)):
    verify_origin(request)
    client_ip = request.client.host if request.client else "unknown"
    if too_many_attempts(client_ip):
        return HTMLResponse(
            code_login_page("Too many incorrect attempts. Please wait 15 minutes."),
            status_code=429,
        )
    if not verify_daily_code(code):
        record_failed_attempt(client_ip)
        return HTMLResponse(code_login_page("That code is incorrect or has expired."), status_code=401)

    now = datetime.now(ZoneInfo(TIME_ZONE))
    tomorrow = datetime.combine(
        now.date().fromordinal(now.date().toordinal() + 1),
        datetime.min.time(),
        tzinfo=ZoneInfo(TIME_ZONE),
    )
    expires_at = int(tomorrow.timestamp())
    token = ACCESS_SERIALIZER.dumps({
        "date": now.date().isoformat(),
        "expires_at": expires_at,
    })
    response = RedirectResponse(url="/", status_code=303)
    secure_cookie = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        ACCESS_COOKIE, token, max_age=max(1, expires_at - int(now.timestamp())),
        httponly=True, secure=secure_cookie, samesite="strict", path="/",
    )
    with ATTEMPT_LOCK:
        FAILED_ATTEMPTS.pop(client_ip, None)
    return response


@app.post("/portal-logout")
def portal_logout(request: Request, _: bool = Depends(require_portal_access)):
    verify_origin(request)
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(ACCESS_COOKIE, path="/")
    return response


@app.post("/internal/generate-daily-code")
def cron_generate_daily_code(request: Request):
    supplied = request.headers.get("x-cron-secret", "")
    if not CRON_SECRET or not secrets.compare_digest(supplied, CRON_SECRET):
        raise HTTPException(status_code=403, detail="Forbidden.")

    # Generation is allowed at any time. The daily state check inside
    # generate_and_email_daily_code() prevents a second email that day.
    with CODE_JOB_LOCK:
        try:
            result = generate_and_email_daily_code()
        except AccessCodeError as exc:
            logging.exception("Daily access-code email failed")
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    logging.info("Daily portal access code email result: %s", result)
    return result


@app.get("/health")
def health():
    return {"status": "ok"}
