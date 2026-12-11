# Tenderite Document Manager — Web Stage 3

This stage adds a FastAPI portal and server-side Tenderite authentication while retaining the existing dashboard scraper, SQLite store and document downloader.

## Authentication flow

1. A user opens `/` and authenticates to the portal using HTTP Basic credentials.
2. If no Tenderite session exists (or the saved session has expired), the portal displays a Tenderite login form.
3. The user submits their Tenderite email/phone and password over HTTPS.
4. Headless Playwright on the server signs in, waits for Tenderite's post-login redirect to `/dashboard.php`, navigates to `/prequalification/prequalification_dashboard.php`, verifies `#team .member-info`, and saves Playwright storage state.
5. The portal returns to `/`, reads applications due today in `Africa/Blantyre`, scans each remote Order ID directory, downloads missing supported files, and lists all available local files.

Tenderite credentials are not written to disk or logs. The session JSON is sensitive and is stored under `DATA_DIR`.

## Local Windows test

PowerShell, from this folder:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
$env:PORTAL_USERNAME = "portal-admin"
$env:PORTAL_PASSWORD = "set-a-long-local-password"
$env:DATA_DIR = "$PWD\data"
uvicorn webapp:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. The browser will first ask for the portal username/password (HTTP Basic). Then enter Tenderite credentials in the portal form.

## Render deployment

Deploy this repository as a **Docker web service** using the included `Dockerfile`.

Attach a Render persistent disk mounted at `/var/data`, then set these environment variables:

- `DATA_DIR=/var/data`
- `DOWNLOAD_ROOT=/var/data/Documents`
- `PORTAL_USERNAME` — a username for access to this portal
- `PORTAL_PASSWORD` — a long, unique portal password

The app stores the SQLite database and Tenderite session under the persistent disk; downloaded documents are stored at `/var/data/Documents`. Do not deploy without the persistent disk: Render's ordinary container filesystem is ephemeral.

Keep the service at one Uvicorn worker because this version uses a process-local lock and SQLite. Do not commit session files, credentials, database files or downloaded documents.

## Routes

- `GET /` — validate session, synchronise today's due applications and list local documents.
- `POST /connect` — perform server-side Tenderite login and capture session.
- `POST /disconnect` — remove the saved Tenderite session.
- `GET /download/{order_id}/{filename}` — protected document download.
- `GET /health` — health check.

## Notes

- Tenderite's login page currently labels the username field "Email or phone number" and redirects successful logins to `/dashboard.php`; the automation then navigates to the prequalification dashboard.
- This implementation expects no CAPTCHA or multi-factor challenge. If Tenderite introduces one, the login flow will need an additional verification step.
- The downloader's source-directory requests are still public-directory requests, as in the existing project. The Tenderite browser session is used to read the dashboard.
- This is a first deployment stage. Before wider production use, add automated tests, backups for the persistent disk, and a controlled session-refresh procedure.
