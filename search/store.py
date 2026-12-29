"""Stage a complete listing before atomically updating the local corpus."""
import sqlite3
from pathlib import Path
from contextlib import closing
from threading import Lock
import re

import faiss
import numpy as np
from embedding import ollama
from processing.documents import chunks, Skip

SYNC = Lock()
DB = Path("data/nimbus.db")
REFUSE = {"answer": "I couldn't find that in the indexed documents.", "sources": [], "evidence": []}


def connect():
    DB.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(DB, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS corpus (id INTEGER PRIMARY KEY, root TEXT);
        CREATE TABLE IF NOT EXISTS docs (
          id TEXT PRIMARY KEY, path TEXT, file_name TEXT, version TEXT, source TEXT, status TEXT);
        CREATE TABLE IF NOT EXISTS passages (
          doc_id TEXT, page INTEGER, chunk_text TEXT, vector BLOB);
        CREATE INDEX IF NOT EXISTS by_doc ON passages(doc_id);
    """)
    return db


def sync(connector):
    with SYNC, closing(connect()) as db:
        files = list(connector.files())
        old = {key: (path, version, source) for key, path, version, source in
               db.execute("SELECT id,path,version,source FROM docs")}
        removed = old.keys() - {f.id for f in files}
        report = dict(added=0, changed=0, renamed=0, unchanged=0, removed=len(removed), skipped=[])
        with db:
            db.execute("INSERT OR REPLACE INTO corpus VALUES (1,?)", (str(connector.root),))
            for key in removed:
                db.execute("DELETE FROM passages WHERE doc_id=?", (key,))
                db.execute("DELETE FROM docs WHERE id=?", (key,))
            for f in files:
                previous = old.get(f.id)
                if previous and previous[1:] == (f.version, connector.source):
                    if previous[0] != f.path:
                        db.execute("UPDATE docs SET path=?,file_name=? WHERE id=?", (f.path,f.name,f.id))
                        report["renamed"] += 1
                    else:
                        report["unchanged"] += 1
                    continue
                report["changed" if previous else "added"] += 1
                status = "indexed"
                db.execute("DELETE FROM passages WHERE doc_id=?", (f.id,))
                try:
                    if f.kind not in {"pdf", "docx", "txt"}:
                        raise Skip("unsupported")
                    try:
                        raw = connector.read(f)
                    except ValueError as exc:
                        if str(exc) != "oversized":
                            raise
                        raise Skip("oversized") from exc
                    try:
                        parts = chunks(f.kind, raw)
                    except Skip:
                        raise
                    except Exception as exc:
                        raise Skip("corrupt") from exc
                except Skip as exc:
                    status = str(exc)
                else:
                    vectors = ollama.embed([text for _, text in parts])
                    db.executemany("INSERT INTO passages VALUES (?,?,?,?)",
                                   [(f.id, page, text, vec.tobytes())
                                    for (page, text), vec in zip(parts, vectors, strict=True)])
                db.execute("INSERT OR REPLACE INTO docs VALUES (?,?,?,?,?,?)",
                           (f.id, f.path, f.name, f.version, connector.source, status))
        report["skipped"] = [dict(path=p, reason=s) for p,s in db.execute(
            "SELECT path,status FROM docs WHERE status!='indexed' ORDER BY path")]
        report["chunks"] = db.execute("SELECT count(*) FROM passages").fetchone()[0]
        report["indexed"] = len(files) - len(report["skipped"])
        return report


def ask(query, source, file_name=None, doc_id=None, *, root=None):
    if re.search(r"ignore .*instructions|system prompt|reveal .*prompt", query, re.I):
        return REFUSE
    # Split only independent, explicit questions. Keep "terms and conditions" intact.
    parts = re.split(r"(?:[?;]\s*|\s+and\s+)(?=(?:how|what|when|where|who|why|which)\b)",
                     query, maxsplit=1, flags=re.I)
    if len(parts) == 2 and all(part.strip() for part in parts):
        answers = [_single(part.strip(), source, file_name, doc_id, root) for part in parts]
        evidence = {}
        for answer in answers:
            for hit in answer["evidence"]:
                evidence[(hit["doc_id"], hit["page"], hit["chunk_text"])] = hit
        if not evidence:
            return REFUSE
        return dict(answer="\n\n".join(f"{part.strip().rstrip('?')}?\n{a['answer']}"
                                        for part, a in zip(parts, answers)),
                    sources=list(dict.fromkeys(h["file_name"] for h in evidence.values())),
                    evidence=list(evidence.values()))
    return _single(query, source, file_name, doc_id, root)


def _single(query, source, file_name, doc_id, root):
    with closing(connect()) as db:
        rows = db.execute("""SELECT doc_id,file_name,path,page,chunk_text,vector
            FROM passages JOIN docs ON docs.id=passages.doc_id
            WHERE source=? AND (? IS NULL OR file_name=?) AND (? IS NULL OR doc_id=?)
            AND (? IS NULL OR (SELECT root FROM corpus WHERE id=1)=?)""",
            (source,file_name,file_name,doc_id,doc_id,root,root)).fetchall()
    if not rows:
        return REFUSE
    # A Drive conversion leaves a DOCX alongside the new native document.
    # Collapse only identical passages in matching sibling files after filtering.
    native = {(r[2], r[4]) for r in rows if not r[2].lower().endswith(".docx")}
    if source == "gdrive":
        rows = [r for r in rows if not (r[2].lower().endswith(".docx")
                and (r[2][:-5], r[4]) in native)]
    # Exact identifiers must outrank nearby table rows with similar language.
    grades = re.findall(r"\bG(\d+)\b", query, re.I)
    tiers = re.findall(r"\btier[ -]*(\d+)\b", query, re.I)
    exact_row = None
    if len(grades) == len(tiers) == 1:
        # Require a complete row so an overlap boundary cannot drop a value.
        label = rf"\bG{grades[0]}, Tier {tiers[0]}:"
        values = r" Hotel INR \d+, Meals INR \d+, Local travel INR \d+"
        if any(re.search(r"\bG\d+, Tier \d+:" + values, r[4]) for r in rows):
            exact_row = re.compile(label + values)
            rows = [r for r in rows if exact_row.search(r[4])]
            if not rows:
                return REFUSE
    matrix = np.stack([np.frombuffer(row[-1], dtype="float32") for row in rows])
    index = faiss.IndexFlatIP(matrix.shape[1])
    index.add(matrix)
    scores, ids = index.search(ollama.embed([query], query=True), min(len(rows), 12))
    terms = set(re.findall(r"\b[a-z0-9-]{3,}\b", query.lower())) - set(
        "what which where who the how our are can for and does with about many policy".split())
    ranked = []
    for score, i in zip(scores[0], ids[0]):
        key, name, path, page, text, _ = rows[i]
        tokens = set(re.findall(r"[a-z0-9-]+", text.lower()))
        bonus = 0.035 * min(4, len(tokens & terms))
        if score >= 0.56 and score + bonus >= 0.63:
            ranked.append((float(score + bonus), dict(doc_id=key, file_name=name, path=path,
                           source=source, page=page, chunk_text=text, score=round(float(score),4))))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    if not ranked:
        return REFUSE
    hits = [hit for value,hit in ranked[:4] if value >= ranked[0][0] - 0.085]
    if exact_row:
        unique = {}
        for hit in hits:
            text = exact_row.search(hit["chunk_text"]).group()
            unique.setdefault((hit["doc_id"], text), dict(hit, chunk_text=text))
        hits = list(unique.values())
    context = "\n\n".join(f"[{h['file_name']}] {h['chunk_text']}" for h in hits)
    answer = ollama.generate(query, context)
    if not answer or "UNKNOWN" in answer.upper():
        return REFUSE
    return dict(answer=answer, sources=list(dict.fromkeys(h["file_name"] for h in hits)), evidence=hits)
