"""Exercise the supplied fixture through HTTP routes without touching the real index."""
from pathlib import Path
import os
import shutil
import tempfile
import re
from unittest.mock import patch

from fastapi.testclient import TestClient
from api.main import app
from search import store

CASES = [
    ("What is our refund policy?", "14 days", "Refund_Policy.pdf"),
    ("What are our company policies on compliance?", "2,?000", "Compliance_Policy.docx"),
    ("How many earned leaves does an intern get?", r"\b6\b|six", "Leave_Policy.docx"),
    ("What is the hotel limit for grade G7 in a Tier 2 city?", "6,?400", "Travel_Expense_Policy.pdf"),
    ("What should I do if I lose my laptop?", "(2|two) hours", "IT_Security_SOP.txt"),
    ("What does SOP-SEC-014 cover?", "laptop", "IT_Security_SOP.txt"),
    ("What is the annual learning budget?", "25,?000", "Employee_Handbook.pdf"),
    ("What are the payment terms with Kaveri Logistics?", "", None),
    ("When are supplier deliveries?", "Tuesday.*Friday", "Supplier_Email.txt"),
    ("What is the CEO's salary?", "", None),
    ("What is our stock option policy?", "", None),
]


def check(client, query, pattern, source):
    result = client.post("/ask", json={"query": query}).raise_for_status().json()
    print(query, result["answer"], result["sources"], flush=True)
    if source:
        assert source in result["sources"] and re.search(pattern, result["answer"], re.I)
    else:
        assert result == store.REFUSE
    assert "365 days" not in str(result)


def run(tmp):
    fixtures = Path("nimbus_sample_data")
    folder = tmp / "drive"
    shutil.copytree(fixtures / "drive_upload", folder)
    os.environ["NIMBUS_LOCAL"] = str(folder)
    with patch.object(store, "DB", tmp / "sample.db"), TestClient(app) as client:
        def sync():
            report = client.post("/sync-drive").raise_for_status().json()
            print(report, flush=True)
            return report
        initial = sync()
        assert initial["indexed"] == 8 and len(initial["skipped"]) == 5
        assert sync()["unchanged"] == 13
        for case in CASES:
            check(client, *case)
        shutil.copyfile(fixtures / "sync_changes/Refund_Policy.pdf", folder / "Policies/Refund_Policy.pdf")
        (folder / "SOPs/IT_Security_SOP.txt").rename(folder / "SOPs/SOP-SEC-014.txt")
        (folder / "HR/Leave_Policy.docx").unlink()
        report = sync()
        assert report["changed"] == report["renamed"] == report["removed"] == 1
        check(client, CASES[0][0], "10 days", CASES[0][2])
        check(client, CASES[5][0], "laptop", "SOP-SEC-014.txt")
        check(client, CASES[2][0], "", None)
        print("All 14 question checks passed.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run(Path(directory))
