"""Render Cron Job entry point: trigger daily code email on the web service."""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


base_url = os.getenv("PORTAL_BASE_URL", "").rstrip("/")
secret = os.getenv("CRON_SECRET", "")
if not base_url or not secret:
    raise SystemExit("PORTAL_BASE_URL and CRON_SECRET must be configured.")

request = Request(
    f"{base_url}/internal/generate-daily-code",
    data=b"",
    headers={"X-Cron-Secret": secret, "Content-Type": "application/json"},
    method="POST",
)
try:
    with urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
        print(json.dumps(result))
except HTTPError as exc:
    detail = exc.read().decode("utf-8", errors="replace")
    print(f"Daily access-code job failed: HTTP {exc.code}: {detail}", file=sys.stderr)
    raise SystemExit(1)
except URLError as exc:
    print(f"Could not reach the Tenderite portal: {exc}", file=sys.stderr)
    raise SystemExit(1)
