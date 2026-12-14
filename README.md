# Tenderite Document Manager — Daily Access Code Edition

FastAPI portal for collecting and presenting Tenderite prequalification documents due today.

## Portal access

The portal is unlocked using a five-character daily code emailed from `f1ft33n05@gmail.com` to the three configured recipients:

- `none2dip@gmail.com`
- `amadkadar@yahoo.com`
- `reelzak47@gmail.com`

At the scheduled time, GitHub Actions calls the web service. The first successful request on any Malawi calendar day (`Africa/Blantyre`) generates the code. The service generates a random five-character code, emails it through the Gmail API over HTTPS, and stores only an HMAC hash in its configured state file. The code expires at midnight Malawi time. The access cookie is HTTP-only, SameSite strict, and expires at the same midnight boundary.

The access code is separate from Tenderite authentication. After unlocking the portal, users still connect the Tenderite account when the saved Tenderite session is missing or expired.

Failed code attempts are rate-limited per client IP (eight attempts per 15 minutes). Keep the web service at one worker; this version uses process-local locks and SQLite.

## Gmail API setup (one-time)

Render Free blocks outbound SMTP ports 25, 465 and 587. This project therefore sends through the Gmail API over HTTPS (port 443).

1. In Google Cloud Console, create/select a project and enable the **Gmail API**.
2. Configure the Google Auth Platform OAuth consent screen. For a personal Gmail account, choose **External** and complete the required app details. While the app is in Testing, add `f1ft33n05@gmail.com` as a test user.
3. Create an OAuth Client ID with application type **Desktop app** and download its JSON file. Save it beside `gmail_oauth_setup.py` as `credentials.json` (do not commit this file).
4. On your local Windows computer, run:

   ```powershell
   python -m pip install google-auth-oauthlib
   python gmail_oauth_setup.py
   ```

5. Sign in as `f1ft33n05@gmail.com` in the browser window and grant the Gmail send permission. The script prints `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` and `GMAIL_REFRESH_TOKEN`.
6. Add those three values as **Render environment variables**. Keep them secret. Do not put `credentials.json` or the refresh token in GitHub.
7. The Gmail API sends messages as the authorized Gmail account. The configured `GMAIL_SENDER` should remain `f1ft33n05@gmail.com`.

If the OAuth consent screen remains in **Testing**, Google refresh tokens for External apps generally expire after seven days when Gmail scopes are requested. To avoid recurring reauthorization, publish the OAuth app to **In production**. Google may show an unverified-app warning and may require verification for broader distribution; this app is only authorizing the owner's own Gmail account. Keep the scope limited to `https://www.googleapis.com/auth/gmail.send`.

## Render web service configuration

Deploy as a Docker web service using the included `Dockerfile`. Attach a persistent disk mounted at `/var/data`.

Set these environment variables on the **web service**:

| Variable | Value |
|---|---|
| `DATA_DIR` | `/var/data` |
| `DOWNLOAD_ROOT` | `/var/data/Documents` |
| `GMAIL_SENDER` | `f1ft33n05@gmail.com` |
| `GMAIL_CLIENT_ID` | OAuth Desktop client ID (secret configuration) |
| `GMAIL_CLIENT_SECRET` | OAuth Desktop client secret |
| `GMAIL_REFRESH_TOKEN` | Gmail OAuth refresh token (secret) |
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

Set the required environment variables in PowerShell, including the Gmail OAuth environment variables and the application secrets. The app will not allow access if `PORTAL_CODE_SECRET` is missing.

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
