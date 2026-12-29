"""Read-only Google Drive and a local folder adapter for reproducible tests."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
from google.oauth2.service_account import Credentials
from google.auth.transport.requests import AuthorizedSession

BASE = "https://www.googleapis.com/drive/v3/files"
NATIVE = "application/vnd.google-apps.document"
FOLDER = "application/vnd.google-apps.folder"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
KINDS = {NATIVE: "docx", DOCX: "docx", "application/pdf": "pdf", "text/plain": "txt"}
EXCLUDE = {"archive", "restricted"}
LIMIT = 12 * 1024 * 1024


@dataclass(frozen=True)
class File:
    id: str
    path: str
    version: str
    kind: str
    native: bool = False

    @property
    def name(self):
        return self.path.split("/")[-1]


class Drive:
    source = "gdrive"

    def __init__(self):
        self.root = os.environ["DRIVE_FOLDER_ID"]
        if not re.fullmatch(r"[\w-]+", self.root):
            raise ValueError("Expected a folder ID")
        creds = Credentials.from_service_account_file(
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"],
            scopes=["https://www.googleapis.com/auth/drive.readonly"])
        self.session = AuthorizedSession(creds)

    def files(self):
        root = self.session.get(f"{BASE}/{self.root}", params={
            "fields": "name,mimeType,trashed", "supportsAllDrives": True}, timeout=30)
        root.raise_for_status()
        meta = root.json()
        if (meta["mimeType"] != FOLDER or meta.get("trashed")
                or meta["name"].strip().casefold() in EXCLUDE):
            raise ValueError("Invalid root")
        pending = [(self.root, "")]
        while pending:
            folder, prefix = pending.pop()
            params = {"q": f"'{folder}' in parents and trashed=false",
                      "fields": "nextPageToken,incompleteSearch,files(id,name,mimeType,version,modifiedTime)",
                      "pageSize": 1000, "supportsAllDrives": True,
                      "includeItemsFromAllDrives": True}
            while True:
                response = self.session.get(BASE, params=params, timeout=30)
                response.raise_for_status()
                page = response.json()
                if page.get("incompleteSearch"):
                    raise RuntimeError("Incomplete listing")
                for item in page["files"]:
                    name = item["name"].replace("/", "_")
                    path = prefix + name
                    mime = item["mimeType"]
                    if mime == FOLDER:
                        if name.strip().casefold() not in EXCLUDE:
                            pending.append((item["id"], path + "/"))
                    else:
                        yield File(item["id"], path, item.get("version") or item["modifiedTime"],
                                   KINDS.get(mime, ""), mime == NATIVE)
                if not page.get("nextPageToken"):
                    break
                params["pageToken"] = page["nextPageToken"]

    def read(self, file):
        url = f"{BASE}/{file.id}"
        params = {"alt": "media", "supportsAllDrives": True}
        if file.native:
            url += "/export"
            params = {"mimeType": DOCX}
        with self.session.get(url, params=params, timeout=60, stream=True) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_content(65536):
                data.extend(block)
                if len(data) > LIMIT:
                    raise ValueError("oversized")
            return bytes(data)


class Local:
    source = "local"

    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir() or self.root.name.casefold() in EXCLUDE:
            raise ValueError("Invalid local folder")

    def files(self):
        for folder, dirs, names in os.walk(self.root, onerror=self.raise_error):
            dirs[:] = [d for d in dirs if d.strip().casefold() not in EXCLUDE]
            for name in names:
                path = Path(folder) / name
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                yield File(f"{stat.st_dev}-{stat.st_ino}", path.relative_to(self.root).as_posix(),
                           f"{stat.st_mtime_ns}-{stat.st_size}", path.suffix[1:].lower())

    @staticmethod
    def raise_error(exc):
        raise exc

    def read(self, file):
        path = self.root / file.path
        if path.stat().st_size > LIMIT:
            raise ValueError("oversized")
        return path.read_bytes()
