import os
from pathlib import Path
from threading import Lock
from fastapi import BackgroundTasks
from fastapi.responses import FileResponse
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
import httpx
from connectors.drive import Drive, Local
from search.store import sync, ask

app = FastAPI(title="Nimbus · Drive Q&A")


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=1, max_length=800)
    file_name: str | None = None
    doc_id: str | None = None


@app.post("/sync-drive")
def sync_drive():
    try:
        local = os.getenv("NIMBUS_LOCAL")
        return sync(Local(local) if local else Drive())
    except httpx.HTTPError:
        raise HTTPException(503, "Check Ollama and nomic-embed-text.") from None
    except Exception:
        raise HTTPException(503, "Sync failed. Check folder access, credentials and storage.") from None


@app.post("/ask")
def question(body: Question):
    try:
        local = os.getenv("NIMBUS_LOCAL")
        root = str(Path(local).resolve()) if local else os.getenv("DRIVE_FOLDER_ID", "")
        return ask(body.query, "local" if local else "gdrive",
                   body.file_name, body.doc_id, root=root)
    except httpx.HTTPError:
        raise HTTPException(503, "Check Ollama and installed models.") from None


@app.get("/")
def home():
    return FileResponse(Path(__file__).resolve().parents[1] / "web" / "index.html")


@app.get("/status")
def status():
    return {"source": "local" if os.getenv("NIMBUS_LOCAL") else "gdrive", **job}



job = {"state": "idle"}
gate = Lock()


def run_sync():
    global job
    try:
        job = {"state": "complete", "report": sync_drive()}
    except HTTPException as exc:
        job = {"state": "failed", "detail": exc.detail}
    finally:
        gate.release()


@app.post("/sync-jobs", status_code=202)
def start_sync(tasks: BackgroundTasks):
    global job
    if not gate.acquire(blocking=False):
        raise HTTPException(409, "A sync is already running.")
    job = {"state": "running"}
    tasks.add_task(run_sync)
    return job
