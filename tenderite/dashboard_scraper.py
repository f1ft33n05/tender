import re
from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

DASHBOARD_URL = "https://tenderite.net/prequalification/prequalification_dashboard.php"
LOGIN_URL = "https://tenderite.net/login.php"

class DashboardAuthenticationError(RuntimeError):
    pass

def parse_dashboard_html(html: str):
    """Extract application reference, due date, client and Order ID from dashboard cards."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("#team .member-info")
    records = []

    for card in cards:
        text = card.get_text(" ", strip=True)
        heading = card.find("h4")
        if not heading:
            continue

        due_match = re.search(
            r"Deadline\s*:\s*(\d{4}-\d{2}-\d{2})",
            text,
            flags=re.IGNORECASE
        )
        order_match = re.search(
            r"Order\s*ID\s*:\s*(\d+)",
            text,
            flags=re.IGNORECASE
        )
        client_match = re.search(
            r"Order\s*Client\s*:\s*(.*?)(?=\s+Order\s*ID\s*:|$)",
            text,
            flags=re.IGNORECASE
        )

        if not due_match or not order_match:
            continue

        due_date = due_match.group(1)
        # Reject malformed calendar dates rather than allowing bad data into the queue.
        datetime.strptime(due_date, "%Y-%m-%d")

        records.append({
            "application": heading.get_text(" ", strip=True),
            "order_id": order_match.group(1),
            "due_date": due_date,
            "client": client_match.group(1).strip() if client_match else ""
        })

    # A dashboard can contain duplicate cards; retain one record per Order ID.
    unique = {}
    for record in records:
        unique[record["order_id"]] = record
    return list(unique.values())

def fetch_applications(session_state_path, headless=True):
    """Load a previously captured Playwright session and read the live dashboard."""
    from pathlib import Path

    state_path = Path(session_state_path)
    if not state_path.exists():
        raise FileNotFoundError(
            f"Session file not found: {state_path}. Run capture_session.py first."
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(storage_state=str(state_path))
        page = context.new_page()
        try:
            page.goto(DASHBOARD_URL, wait_until="domcontentloaded", timeout=60000)
            try:
                page.locator("#team .member-info").first.wait_for(timeout=15000)
            except PlaywrightTimeoutError:
                pass

            current_url = page.url.lower()
            if "login.php" in current_url or page.locator('input[type="password"]').count() > 0:
                raise DashboardAuthenticationError(
                    "Tenderite redirected to the login page. The saved session may have expired; "
                    "run capture_session.py again."
                )

            html = page.content()
            records = parse_dashboard_html(html)
            if not records:
                raise RuntimeError(
                    "No application records were extracted. The dashboard structure may have "
                    "changed, or the page did not finish loading."
                )
            return records
        finally:
            context.close()
            browser.close()
