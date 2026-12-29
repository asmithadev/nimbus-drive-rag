"""Run the 11 original Nimbus questions and a cross-document check against a synced, running Drive instance."""
import argparse
import re

import httpx
from evaluate import CASES


def run(client):
    status = client.get("/status").raise_for_status().json()
    if status["source"] != "gdrive":
        raise SystemExit("This check requires the Google Drive adapter.")
    if status["state"] in ("failed", "running"):
        raise SystemExit("Complete the Drive sync before evaluation.")
    for query, pattern, source in CASES:
        result = client.post("/ask", json={"query": query}).raise_for_status().json()
        if source:
            expected = source.removesuffix(".docx")
            passed = (expected in result["sources"] and re.search(pattern, result["answer"], re.I)
                      and result["evidence"] and all(h["source"] == "gdrive" for h in result["evidence"]))
        else:
            passed = (not result["sources"] and not result["evidence"]
                      and "couldn't find" in result["answer"])
        if source == "Travel_Expense_Policy.pdf":
            passed = passed and result["evidence"][0]["page"] == 1 and (
                "G7, Tier 2: Hotel INR 6400" in result["evidence"][0]["chunk_text"])
        if not passed:
            raise SystemExit(f"Unexpected answer or evidence for {query}")
        print("PASS", query, flush=True)


    query = "What is our refund policy and how quickly should I report a stolen laptop?"
    result = client.post("/ask", json={"query": query}).raise_for_status().json()
    if (not {"Refund_Policy.pdf", "IT_Security_SOP.txt"}.issubset(result["sources"])
            or "14 days" not in result["answer"] or not re.search(r"(2|two) hours", result["answer"], re.I)):
        raise SystemExit("Missing evidence for the combined policy and incident question.")
    print("PASS", query)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8130)
    with httpx.Client(base_url=f"http://127.0.0.1:{parser.parse_args().port}", timeout=180) as client:
        run(client)
