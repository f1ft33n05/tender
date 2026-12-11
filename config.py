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
PORTAL_USERNAME = os.getenv("PORTAL_USERNAME", "autolubellw@gmail.com")
PORTAL_PASSWORD = os.getenv("PORTAL_PASSWORD", "Autolube321")
