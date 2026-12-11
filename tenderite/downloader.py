from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote
import re
import zipfile
import io
import requests
from bs4 import BeautifulSoup

from config import (
    BASE_DIRECTORY_URL, DOWNLOAD_ROOT, SUPPORTED_EXTENSIONS,
    REQUEST_TIMEOUT, USER_AGENT
)

class DirectoryDownloadError(Exception):
    pass

def safe_filename(filename: str) -> str:
    filename = Path(filename).name.strip()

    # Remove characters that are unsafe in Windows filenames.
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', filename)

    # Remove trailing spaces and periods.
    filename = filename.rstrip(" .")

    if not filename or filename in {".", ".."}:
        raise ValueError("Unsafe or empty filename")

    return filename

def looks_like_supported_document(filename: str) -> bool:
    return Path(filename).suffix.lower() in SUPPORTED_EXTENSIONS

def validate_document(filename: str, content: bytes) -> bool:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return content.startswith(b"%PDF-")
    if ext == ".doc":
        # Legacy Microsoft Word binary files use the OLE Compound File signature.
        return content.startswith(bytes.fromhex("D0CF11E0A1B11AE1"))
    if ext == ".docx":
        # DOCX is a ZIP package containing Word's document structure.
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = set(archive.namelist())
                return "[Content_Types].xml" in names and "word/document.xml" in names
        except (zipfile.BadZipFile, OSError):
            return False
    return False

class Downloader:
    def __init__(self, store, session=None):
        self.store = store
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})


    def scan_directory(self, order_id: str):
        directory_url = urljoin(BASE_DIRECTORY_URL.rstrip("/") + "/", f"{order_id}/")
        response = self.session.get(directory_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()

        # TEMPORARY DIAGNOSTICS
        print(f"\nScanning remote directory: {directory_url}")
        print(f"HTTP status: {response.status_code}")
        print(f"Response URL: {response.url}")

        soup = BeautifulSoup(response.text, "html.parser")

        for link in soup.find_all("a", href=True):
            print("Found link:", repr(link.get("href")))

        # Guard against redirects to an unrelated host.
        if urlparse(response.url).netloc.lower() != urlparse(BASE_DIRECTORY_URL).netloc.lower():
            raise DirectoryDownloadError(
                "Directory request redirected to an unexpected host"
            )

        found = {}

        
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"]
            file_url = urljoin(response.url, href)
            parsed = urlparse(file_url)

            print(f"\nChecking href: {href!r}")
            print(f"Parsed path: {parsed.path!r}")

            if parsed.netloc.lower() != urlparse(BASE_DIRECTORY_URL).netloc.lower():
                print("REJECTED: Different host")
                continue

            if parsed.path.endswith("/"):
                print("REJECTED: Directory link")
                continue

            raw_filename = parsed.path.rsplit("/", 1)[-1]
            print(f"Raw filename: {raw_filename!r}")

            try:
                filename = safe_filename(raw_filename)
                print(f"Safe filename: {filename!r}")
            except ValueError as exc:
                print(f"REJECTED by safe_filename: {exc}")
                continue

            supported = looks_like_supported_document(filename)
            print(f"Supported document: {supported}")

            if not supported:
                print("REJECTED: Unsupported extension")
                continue

            expected_prefix = urlparse(directory_url).path
            print(f"Expected prefix: {expected_prefix!r}")

            if not parsed.path.startswith(expected_prefix):
                print("REJECTED: Outside expected directory")
                continue

            relative_path = parsed.path[len(expected_prefix):]
            print(f"Relative path: {relative_path!r}")

            if not relative_path or "/" in relative_path:
                print("REJECTED: Not a direct child file")
                continue

            found[filename] = file_url
            print("ACCEPTED:", filename)

        print(f"Supported documents found: {len(found)}")
        for filename in found:
            print("Document:", filename)

        return found

    def download_one(self, order_id: str, filename: str, file_url: str):
        target_dir = DOWNLOAD_ROOT / order_id
        target_dir.mkdir(parents=True, exist_ok=True)
        destination = target_dir / filename

        if destination.exists() and destination.stat().st_size > 0:
            # Existing local files are retained; we do not overwrite silently.
            self.store.update_document(order_id, filename, "downloaded", destination)
            return "already_present"

        response = self.session.get(file_url, timeout=REQUEST_TIMEOUT, stream=True)
        response.raise_for_status()

        temp_path = destination.with_name(destination.name + ".part")
        first_chunk = b""
        try:
            with temp_path.open("wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 128):
                    if chunk:
                        if not first_chunk:
                            first_chunk = chunk[:8192]
                        output.write(chunk)

            # Validate the completed file using a bounded read for PDF/DOC.
            with temp_path.open("rb") as source:
                header = source.read()
            if not validate_document(filename, header):
                raise DirectoryDownloadError("Downloaded content did not match the file extension")

            temp_path.replace(destination)
            self.store.update_document(order_id, filename, "downloaded", destination)
            return "downloaded"
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def process_order(self, order_id: str, due_date: str):
        try:
            documents = self.scan_directory(order_id)
            if not documents:
                self.store.update_application(order_id, due_date, "pending_documents")
                return {"order_id": order_id, "status": "pending_documents",
                        "downloaded": 0, "failed": 0}

            downloaded = failed = 0
            for filename, file_url in documents.items():
                try:
                    result = self.download_one(order_id, filename, file_url)
                    if result == "downloaded":
                        downloaded += 1
                except Exception as exc:
                    failed += 1
                    self.store.update_document(order_id, filename, "failed", error=str(exc))

            status = "download_errors" if failed else "completed"
            self.store.update_application(order_id, due_date, status,
                                          f"{failed} file(s) failed" if failed else None)
            return {"order_id": order_id, "status": status,
                    "downloaded": downloaded, "failed": failed}
        except Exception as exc:
            self.store.update_application(order_id, due_date, "pending_documents", str(exc))
            return {"order_id": order_id, "status": "pending_documents",
                    "downloaded": 0, "failed": 0, "error": str(exc)}
