"""Read-only smoke test for a real Nimbus Drive folder, using an isolated database."""
import os
import tempfile
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from api.main import app
from connectors.drive import Drive
from search import store


def verify():
    if os.getenv("NIMBUS_LOCAL"):
        raise SystemExit("Unset NIMBUS_LOCAL to verify the Drive connector.")
    if not all(os.getenv(key) for key in ("GOOGLE_APPLICATION_CREDENTIALS", "DRIVE_FOLDER_ID")):
        raise SystemExit("Set GOOGLE_APPLICATION_CREDENTIALS and DRIVE_FOLDER_ID first.")
    files = list(Drive().files())
    native = {f.id for f in files if f.native}
    if not native:
        raise SystemExit("Convert a sample DOCX to a native Google Doc before testing export.")
    with tempfile.TemporaryDirectory() as tmp, patch.object(store, "DB", Path(tmp)/"test.db"), TestClient(app) as c:
        report = c.post("/sync-drive").raise_for_status().json()
        with closing(store.connect()) as db:
            ids = {row[0] for row in db.execute("SELECT id FROM docs WHERE status='indexed' AND source='gdrive'")}
        if not native.issubset(ids):
            raise SystemExit("At least one native document was not indexed.")
        repeated = c.post("/sync-drive").raise_for_status().json()
        if repeated["unchanged"] != len(files):
            raise SystemExit("The folder changed between syncs. Retry with a stable folder.")
        result = c.post("/ask", json={"query":"What is our refund policy?"}).raise_for_status().json()
        if not result["evidence"] or not all(h["source"]=="gdrive" for h in result["evidence"]):
            raise SystemExit("No Drive evidence returned for the refund question.")
        print("Indexed", report["indexed"], "documents including", len(native), "native Docs.")
        print("Repeated sync and cited Drive answer verified.")


if __name__ == "__main__":
    verify()
