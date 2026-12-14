"""Run locally once to create a Gmail API refresh token for Render."""
import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def main():
    credentials_file = Path("credentials.json")
    if not credentials_file.exists():
        raise SystemExit("Put your downloaded Google OAuth Desktop client file beside this script as credentials.json")
    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not credentials.refresh_token:
        raise SystemExit("Google did not return a refresh token. Revoke this app's access in your Google Account and run again with prompt=consent.")
    print("\nCopy these values into your Render environment variables. Treat them as passwords.\n")
    print("GMAIL_CLIENT_ID=" + credentials.client_id)
    print("GMAIL_CLIENT_SECRET=" + credentials.client_secret)
    print("GMAIL_REFRESH_TOKEN=" + credentials.refresh_token)


if __name__ == "__main__":
    main()
