import os
from pathlib import Path

BASE_DIRECTORY_URL = "https://tenderite.net/prequalification/documents/quotations/"
TIME_ZONE = "Africa/Blantyre"

PROJECT_ROOT = Path(__file__).resolve().parent
# On Render, set DATA_DIR=/var/data and attach a persistent disk there.
DATA_ROOT = Path(os.getenv("DATA_DIR", str(PROJECT_ROOT / "data")))
DOWNLOAD_ROOT = Path(os.getenv("DOWNLOAD_ROOT", str(PROJECT_ROOT / "Documents")))
DATABASE_PATH = DATA_ROOT / "tenderite.db"
SESSION_PATH = DATA_ROOT / "tenderite_session.json"
LOG_PATH = DATA_ROOT / "logs" / "tenderite.log"

SUPPORTED_EXTENSIONS = {".pdf", ".doc", ".docx"}
REQUEST_TIMEOUT = (15, 90)
USER_AGENT = "TenderiteDocumentManager/0.2 (authorized document collection)"

# The portal is private. Set these environment variables locally and on Render.
PORTAL_USERNAME = os.getenv("PORTAL_USERNAME", "")
PORTAL_PASSWORD = os.getenv("PORTAL_PASSWORD", "")

# Daily emailed portal access-code settings (configure as Render environment variables).
# GMAIL_SENDER=f1ft33n05@gmail.com
# GMAIL_APP_PASSWORD=<Google App Password; never commit this>
# ACCESS_CODE_RECIPIENTS=none2dip@gmail.com,amadkadar@yahoo.com,reelzak47@gmail.com
# ACCESS_CODE_PEPPER=<random secret, at least 32 characters>
# PORTAL_CODE_SECRET=<separate random secret for signing browser sessions>
# CRON_SECRET=<separate random secret used by the Render Cron Job>
