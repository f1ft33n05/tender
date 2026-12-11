import html
import logging
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from config import (
    TIME_ZONE, DATABASE_PATH, DOWNLOAD_ROOT, LOG_PATH, SESSION_PATH,
    PORTAL_USERNAME, PORTAL_PASSWORD,
)
from tenderite.database import Store
from tenderite.downloader import Downloader
from tenderite.dashboard_scraper import fetch_applications, DashboardAuthenticationError
from tenderite.session_manager import capture_session, TenderiteLoginError

app = FastAPI(title="Tenderite Document Portal")
security = HTTPBasic()
ID_PATTERN = re.compile(r"^[0-9]+$")
SUPPORTED = {".pdf", ".doc", ".docx"}
SYNC_LOCK = threading.Lock()

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def require_portal_user(credentials: HTTPBasicCredentials = Depends(security)):
    # Fail closed: a public deployment must not run without portal credentials set.
    if not PORTAL_USERNAME or not PORTAL_PASSWORD:
        raise HTTPException(status_code=503, detail="Portal access is not configured.")
    valid_user = secrets.compare_digest(credentials.username, PORTAL_USERNAME)
    valid_password = secrets.compare_digest(credentials.password, PORTAL_PASSWORD)
    if not (valid_user and valid_password):
        raise HTTPException(
            status_code=401,
            detail="Incorrect portal credentials.",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


def login_page(message=""):
    notice = f'<p class="notice">{html.escape(message)}</p>' if message else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect to Tenderite</title><style>
*{{box-sizing:border-box}}body{{font-family:Arial,sans-serif;background:#f4f6f8;margin:0;padding:24px;color:#17202a}}
main{{max-width:440px;margin:7vh auto;background:white;padding:28px;border-radius:14px;box-shadow:0 8px 30px #17202a12}}
h1{{font-size:24px;margin-top:0}}p{{color:#566573;line-height:1.5}}label{{display:block;font-weight:600;margin:18px 0 7px}}
input{{width:100%;padding:13px;border:1px solid #ccd1d1;border-radius:8px;font-size:16px}}
button{{width:100%;margin-top:22px;padding:14px;border:0;border-radius:8px;background:#173f5f;color:white;font-size:16px;font-weight:600}}
.notice{{background:#fff4e5;padding:12px;border-radius:8px;color:#7d4e00}}small{{display:block;margin-top:18px;color:#718096;line-height:1.4}}
</style></head><body><main><h1>Connect to Tenderite</h1>
<p>Sign in to your Tenderite account. Your credentials are used for this login attempt only and are not saved by this application.</p>
{notice}<form method="post" action="/connect" onsubmit="this.querySelector('button').disabled=true;this.querySelector('button').textContent='Connecting…'">
<label for="username">Email or phone number</label><input id="username" name="username" autocomplete="username" required>
<label for="password">Tenderite password</label><input id="password" name="password" type="password" autocomplete="current-password" required>
<button type="submit">Connect to Tenderite</button></form>
<small>After login, the server automatically opens the prequalification dashboard and securely stores the authenticated session.</small>
</main></body></html>"""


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
<form method="post" action="/disconnect"><button type="submit">Disconnect Tenderite</button></form></header>
{content}</main></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home(_: str = Depends(require_portal_user)):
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
    _: str = Depends(require_portal_user),
):
    # Reject cross-site form submissions. Render serves this app over HTTPS.
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Cross-site request rejected.")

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
def disconnect_tenderite(_: str = Depends(require_portal_user)):
    with SYNC_LOCK:
        SESSION_PATH.unlink(missing_ok=True)
    return RedirectResponse(url="/", status_code=303)


@app.get("/download/{order_id}/{filename}")
def download_document(order_id: str, filename: str, _: str = Depends(require_portal_user)):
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


@app.get("/health")
def health():
    return {"status": "ok"}
