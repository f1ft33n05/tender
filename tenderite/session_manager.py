"""Server-side Tenderite login and persistent Playwright session capture."""
import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from config import SESSION_PATH
from .dashboard_scraper import LOGIN_URL, DASHBOARD_URL


class TenderiteLoginError(RuntimeError):
    """Raised when Tenderite login or dashboard verification fails."""


def capture_session(username: str, password: str, session_path: Path = SESSION_PATH) -> Path:
    """Log in headlessly, navigate to the required dashboard and save storage state.

    Credentials are used only for this request. They are never written to disk or logs.
    """
    if not username or not password:
        raise TenderiteLoginError("Username and password are required.")

    session_path = Path(session_path)
    session_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_state = session_path.with_suffix(session_path.suffix + ".tmp")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)

            # Tenderite labels this field "Email or phone number". The selector
            # fallback accommodates small changes to the login page markup.
            try:
                user_field = page.get_by_label(re.compile(r"email or phone number", re.I))
                if user_field.count() == 0:
                    raise LookupError("Accessible username label not found")
            except Exception:
                user_field = page.locator(
                    'input[type="email"], input[name*="email" i], '
                    'input[name*="phone" i], input[type="text"], input[type="tel"]'
                ).first

            password_field = page.locator('input[type="password"]').first
            if user_field.count() == 0 or password_field.count() == 0:
                raise TenderiteLoginError(
                    "Could not identify the Tenderite username and password fields."
                )

            user_field.fill(username)
            password_field.fill(password)


            # Tenderite may render its login control as a link,
            # button, or submit input. Try the available forms.

            submit = page.locator(
                'button[type="submit"], '
                'input[type="submit"], '
                'input[type="button"]'
            ).first

            if submit.count() and submit.is_visible():
                submit.click()

            else:
                login_text = page.get_by_text(
                    re.compile(r"^\s*log in\s*$", re.I)
                ).first

                if login_text.count() and login_text.is_visible():
                    login_text.click()

                else:
                    # Last fallback: submit the actual HTML form.
                    form = page.locator("form").first

                    if form.count():
                        form.evaluate("(element) => element.requestSubmit()")
                    else:
                        raise TenderiteLoginError(
                            "Could not identify Tenderite's login control or form."
                        )


            # Tenderite first redirects to /dashboard.php after successful login.
            try:
                page.wait_for_url("**/dashboard.php", timeout=60000)
            except PlaywrightTimeoutError as exc:
                raise TenderiteLoginError(
                    "Tenderite did not complete the login redirect. Check the credentials "
                    "and whether the site presented an additional verification step."
                ) from exc

            # The scraper requires the prequalification dashboard, not the home dashboard.
            page.goto(DASHBOARD_URL, wait_until="domcontentloaded", timeout=60000)
            try:
                page.locator("#team .member-info").first.wait_for(
                    state="visible", timeout=60000
                )
            except PlaywrightTimeoutError as exc:
                raise TenderiteLoginError(
                    "Login completed, but the prequalification dashboard could not be verified."
                ) from exc

            context.storage_state(path=str(temporary_state))
            os.replace(temporary_state, session_path)
            return session_path
        finally:
            if temporary_state.exists():
                temporary_state.unlink(missing_ok=True)
            context.close()
            browser.close()
