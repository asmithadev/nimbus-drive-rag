import os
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
        return ask(body.query, "local" if os.getenv("NIMBUS_LOCAL") else "gdrive",
                   body.file_name, body.doc_id)
    except httpx.HTTPError:
        raise HTTPException(503, "Check Ollama and installed models.") from None
