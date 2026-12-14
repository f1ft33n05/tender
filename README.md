# Tenderite Document Manager — Daily Access Code Edition

FastAPI portal for collecting and presenting Tenderite prequalification documents due today.

## Portal access

The portal is unlocked using a five-character daily code emailed from `f1ft33n05@gmail.com` to the three configured recipients:

- `none2dip@gmail.com`
- `amadkadar@yahoo.com`
- `reelzak47@gmail.com`

At the scheduled time, GitHub Actions calls the web service. The first successful request on any Malawi calendar day (`Africa/Blantyre`) generates the code. The service generates a random five-character code, emails it through Gmail SMTP, and stores only an HMAC hash on the persistent disk. The code expires at midnight Malawi time. The access cookie is HTTP-only, SameSite strict, and expires at the same midnight boundary.

The access code is separate from Tenderite authentication. After unlocking the portal, users still connect the Tenderite account when the saved Tenderite session is missing or expired.

Failed code attempts are rate-limited per client IP (eight attempts per 15 minutes). Keep the web service at one worker; this version uses process-local locks and SQLite.

## Gmail setup

1. Enable 2-Step Verification on the Google account `f1ft33n05@gmail.com`.
2. Create a Google App Password for this application.
3. Put that App Password in Render as `GMAIL_APP_PASSWORD`. Do not use the normal Gmail account password.
4. Never commit the App Password to Git or share it in chat.

Gmail SMTP uses `smtp.gmail.com` over SSL on port `465`.

## Render web service configuration

Deploy as a Docker web service using the included `Dockerfile`. Attach a persistent disk mounted at `/var/data`.

Set these environment variables on the **web service**:

| Variable | Value |
|---|---|
| `DATA_DIR` | `/var/data` |
| `DOWNLOAD_ROOT` | `/var/data/Documents` |
| `GMAIL_SENDER` | `f1ft33n05@gmail.com` |
| `GMAIL_APP_PASSWORD` | Google App Password (secret) |
| `ACCESS_CODE_RECIPIENTS` | `none2dip@gmail.com,amadkadar@yahoo.com,reelzak47@gmail.com` |
| `ACCESS_CODE_PEPPER` | Random secret, at least 32 characters |
| `PORTAL_CODE_SECRET` | A separate random secret, at least 32 characters |
| `CRON_SECRET` | Another separate random secret, at least 32 characters |

Generate three separate random secrets. For example, locally run `python -c "import secrets; print(secrets.token_urlsafe(48))"` three times and assign one output to each secret variable. Do not reuse the Gmail App Password as any of these secrets.

Do not deploy without the persistent disk: the SQLite database, Tenderite session, downloaded documents and daily access-code hash must survive container restarts.

## Render Cron Job configuration

Create a separate **Cron Job** in Render using the same Git repository and Dockerfile.

- Build command: leave the Docker build configuration as for the web service.
- Command: `python send_daily_code.py`
- Schedule: `0 10 * * *`

Render cron schedules use UTC. `10:00 UTC` is `12:00 noon` in Malawi (`Africa/Blantyre`, UTC+2).

Set these environment variables on the **Cron Job**:

| Variable | Value |
|---|---|
| `PORTAL_BASE_URL` | Public HTTPS URL of the deployed web service, e.g. `https://your-service.onrender.com` |
| `CRON_SECRET` | Exactly the same value configured on the web service |

The cron job does not need the persistent disk; it calls the web service, which writes the code hash to its own persistent disk and sends the email. The endpoint is protected by `CRON_SECRET` and accepts requests at any time. Repeated calls on the same Malawi calendar day do not generate a replacement code or resend the email. The code expires at midnight Malawi time.

## Local testing

Set the required environment variables in PowerShell, including a Gmail App Password and the secrets. The app will not allow access if `PORTAL_CODE_SECRET` is missing.

```powershell
pip install -r requirements.txt
uvicorn webapp:app --host 127.0.0.1 --port 8000
```

The daily email is intended to be triggered by the Render Cron Job. To trigger code generation, call the protected endpoint at any time with the `X-Cron-Secret` header. Only the first successful generation for that Malawi calendar day sends an email.

## Tenderite workflow

1. User enters the daily portal access code.
2. If no Tenderite session exists (or the saved session has expired), the portal displays the Tenderite login form.
3. The user submits Tenderite email/phone and password over HTTPS.
4. Headless Playwright signs in, follows Tenderite's redirect to `/dashboard.php`, navigates to `/prequalification/prequalification_dashboard.php`, verifies `#team .member-info`, and saves the authenticated browser state.
5. The portal reads applications due today in `Africa/Blantyre`, scans each remote Order ID directory, downloads missing supported files and lists local files.

Tenderite credentials are not written to disk or logs. The Tenderite session JSON is sensitive and stored under `DATA_DIR`.

## Routes

- `GET /` — code gate, then dashboard and daily document synchronisation.
- `POST /verify-code` — validates the emailed daily code and issues the browser access cookie.
- `POST /portal-logout` — clears the portal access cookie.
- `POST /connect` — performs Tenderite login and captures session.
- `POST /disconnect` — removes the saved Tenderite session.
- `GET /download/{order_id}/{filename}` — protected document download.
- `POST /internal/generate-daily-code` — protected internal endpoint called by GitHub Actions.
- `GET /health` — health check.

## Security and operations

- Store all secrets in Render environment variables, never in Git.
- The code is not stored in plaintext; only its HMAC digest is persisted.
- The access-code hash is stored on the web service's persistent disk alongside the other application data.
- The portal access cookie is HTTP-only and SameSite strict; it expires at midnight Malawi time.
- The daily code is five characters, so the per-IP failed-attempt limit is important. Keep the portal private and share the code only with the intended recipients.
- Back up the Render persistent disk, including the SQLite database and Tenderite session.
