# Nimbus · Google Drive document Q&A

Ask questions across a Google Drive folder using FastAPI, FAISS and local Ollama models. Every supported answer includes filenames and the passages supplied to the model. The Drive connector only reads files. A separate local adapter runs the same pipeline on the supplied fictional Nimbus Retail dataset.

## Demo

**[Watch the live Google Drive demo (2:14)](https://raw.githubusercontent.com/asmithadev/nimbus-drive-rag/main/demo/Nimbus-Drive.mp4)** · [Open on GitHub](demo/Nimbus-Drive.mp4)

This recording uses a private Google Drive folder and a read-only service account. Watch a full sync, PDF and native Google Docs citations, a filename filter, a restricted-data refusal and a repeat sync. All examples use fictional data.

### Verification results

| Check | Observed result |
| --- | --- |
| Live Drive sync | 15 eligible files, 10 indexed, 41 passages, 5 explained skips |
| Native Google Docs | Both policy documents exported, including the leave table |
| Repeated sync | 13 unchanged and 2 updated in the video. A later sync reused all 15 records. |
| Live sample questions | 12/12 passed, including three refusals and one two-document question |
| Local change simulation | 14/14 checks passed, including edit, rename and deletion |
| Automated tests | 12 passed |

The live folder retains the two Word originals alongside their native conversions. When the name, folder and passage text match, search prefers the native document. An explicit filename filter still permits the Word version. The five skipped inputs were a locked PDF, a corrupt PDF, an image-only PDF, an empty text file and a PNG. Archive and Restricted folders are excluded before download.

### Additional demo · incremental changes

**[Watch the 2:03 captioned video](https://raw.githubusercontent.com/asmithadev/nimbus-drive-rag/main/demo/Nimbus.mp4)** · [Open MP4 on GitHub](demo/Nimbus.mp4)

The recording uses the local Nimbus fixture. It shows background indexing, skipped files, cited answers from multiple formats, a filename filter and a refusal. The final sync replaces a refund policy, renames a security procedure and removes a leave document. The original sample stays intact.

## Install

Use Python 3.12 and [Ollama](https://ollama.com/). Run Ollama Desktop or start `ollama serve` in another terminal.

```sh
git clone https://github.com/asmithadev/nimbus-drive-rag.git
cd nimbus-drive-rag
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
ollama pull nomic-embed-text
ollama pull llama3.2:3b
```

## Connect a Drive folder

1. Enable Google Drive API in a Google Cloud project. Create a dedicated service account and store its JSON key outside the checkout. Keep the key private.
2. Share only the intended test folder with the service account's client email as Viewer. For the sample, upload the contents of drive_upload with the folder hierarchy intact. Convert the two DOCX files to Google Docs to exercise native export. Keep the native names Compliance_Policy and Leave_Policy. Retaining the original DOCX copies is optional.
3. Copy the ID after /folders/ from the shared folder URL. Start the single-worker server with the following environment.

```sh
unset NIMBUS_LOCAL
export GOOGLE_APPLICATION_CREDENTIALS="/absolute/path/to/service-account.json"
export DRIVE_FOLDER_ID="replace_with_folder_id"
python -m uvicorn api.main:app --host 127.0.0.1 --port 8130
```

## Run with local sample files

For a local demo, extract the provided nimbus_sample_data.zip in the repository root. The resulting folder must contain drive_upload and sync_changes. The dataset and credentials are excluded from Git. Use this command instead of the Drive launch command.

```sh
NIMBUS_LOCAL="$PWD/nimbus_sample_data/drive_upload" python -m uvicorn api.main:app --host 127.0.0.1 --port 8130
```

## Browser interface

Open [Nimbus](http://127.0.0.1:8130/), confirm the source label and choose **Sync documents**. Ask a question, optionally limit it to an exact filename, then expand a source to read its passage. The decimal beside a source is its cosine similarity, not a probability.

The UI calls POST /sync-jobs for an asynchronous background sync and polls GET /status for progress. One background job runs at a time per process. Status is held in memory. Search continues against the last committed snapshot while a new one is prepared. An altered source root cannot query the previous folder's snapshot.

## Docker Desktop

Start Ollama on the host and download both models first. For the local fixture, run the following from the checkout with port 8130 free.

```sh
docker build -t nimbus .
docker run --rm -p 127.0.0.1:8130:8130 \
  -e NIMBUS_LOCAL=/sample -v "$PWD/nimbus_sample_data/drive_upload:/sample:ro" \
  -v nimbus-index:/srv/data nimbus
```

The container defaults to http://host.docker.internal:11434. Set OLLAMA_URL to another trusted model server if needed. For Drive, replace the sample mount and NIMBUS_LOCAL with a read-only key mount, GOOGLE_APPLICATION_CREDENTIALS pointing to its in-container path and DRIVE_FOLDER_ID. Use a separate volume for each folder.

## Try the API

Open [interactive API docs](http://127.0.0.1:8130/docs). Execute POST /sync-drive first, then POST /ask. Alternatively run these commands in a second terminal.

```sh
curl -X POST http://127.0.0.1:8130/sync-drive
curl -H 'Content-Type: application/json' http://127.0.0.1:8130/ask \
  -d '{"query":"What is our refund policy?"}'
curl -H 'Content-Type: application/json' http://127.0.0.1:8130/ask \
  -d '{"query":"When are supplier deliveries?","file_name":"Supplier_Email.txt"}'
```

The optional exact filters are file_name and doc_id. Each evidence entry contains doc_id, file_name, path, source, page, chunk_text and the original cosine score. Page numbers refer to PDFs. Text and DOCX use section number 1. Empty or oversized questions return 422. A failed connector or unavailable model returns 503. Check the folder ID, Viewer grant, key path and `ollama list`.

### Example local responses

The following examples omit the long evidence arrays.

```json
{"answer":"Supplier deliveries arrive every Tuesday and Friday.","sources":["Supplier_Email.txt"]}
```

```json
{"answer":"Hotel limit for G7, Tier 2: INR 6400.","sources":["Travel_Expense_Policy.pdf"]}
```

The second question was “What is the hotel limit for grade G7 in a Tier 2 city?” Asking about the CEO's salary or stock options returned an empty source list and “I couldn't find that in the indexed documents.”

### A cross-document example

Ask **“What is our refund policy and how quickly should I report a stolen laptop?”** The live run returned the 14-day refund window from `Refund_Policy.pdf` and the two-hour IT reporting deadline from `IT_Security_SOP.txt`. Both filenames appear in `sources`. The question router splits up to two explicit questions, applies the same metadata filters to each, and merges duplicate citations. It does not resolve pronouns across turns.

## Architecture

```mermaid
flowchart LR
    Drive[Google Drive] --> Sync[Version comparison]
    Sync --> Parse[Parse and chunk]
    Parse --> Embed[Nomic embeddings]
    Embed --> DB[(SQLite)]
    DB --> Search[Filtered FAISS search]
    Query[Question] --> Search
    Search --> Gate{Enough evidence?}
    Gate -->|Yes| LLM[Llama 3.2 + citations]
    Gate -->|No| Refuse[No evidence response]
```

For a single grade and city tier, the travel-table lookup requires a complete matching row before ranking. It returns that row as evidence and removes duplicate overlaps. This rule targets the sample table format. The recordings predate this refinement and show the earlier multi-passage citations.

- **connectors/** traverses nested Drive folders with pagination, checks for incomplete listings, downloads PDF, DOCX and TXT bytes and exports native Google Docs to DOCX. It skips Archive and Restricted folders by name. Shortcuts are unsupported.
- **processing/** reads PDFs with PyMuPDF, preserves the sample expense-table labels and associates DOCX table cells with column headers. Text falls back from UTF-8 to Latin-1. Each page is normalized and split into windows of 160 words with 25 words of overlap. Common embedded override lines are removed.
- **embedding/** batches up to 16 documents per Ollama request, using nomic-embed-text with separate search_document and search_query prefixes. Vectors are normalized for cosine similarity.
- **search/** persists text, metadata and float32 embeddings in SQLite under data/. Each sync compares the full listing with saved IDs and versions. Unchanged files reuse embeddings. A rename without a version change updates metadata. A new Drive version triggers reindexing. Missing IDs are removed. Listing failures and unexpected embedding errors preserve the last committed index. Unsupported, empty, locked, corrupt and scanned files are reported individually.
- **api/** filters the stored rows, builds an exact FAISS IndexFlatIP and searches up to 12 neighbors. Cosine must reach 0.56. Each shared content term adds 0.035, capped at four terms. A combined score of 0.63 is required. Up to four passages within 0.085 of the best score go to Llama 3.2 3B. Missing evidence or an UNKNOWN answer returns a refusal with no sources. The ranking settings are heuristics for this small dataset.

## Verification

```sh
python -m unittest -v
python evaluate.py
```

Unit tests simulate Drive pagination, native export, incomplete listings, cache reuse, rollback, filtering and input handling. The evaluation uses the local sample, a temporary copy, a separate database and real Ollama models. It checks answers and sources for 11 questions, then changes the refund PDF, renames the security SOP and deletes the leave policy in the temporary copy. It checks that the refund period changes from 14 to 10 days, the SOP citation changes and deleted leave data cannot be retrieved.

Local run: eight documents, 39 passages, five explained skips, 13 unchanged files on repeat sync, 14/14 question checks passed. These checks use selected answer phrases and filenames. They do not measure general accuracy or validate Google credentials.

## Live Drive check

After configuring a dedicated Drive folder with the original sample data and both native policy documents, run `unset NIMBUS_LOCAL` followed by `python verify_drive.py`. This read-only check uses a temporary SQLite database, validates native export, checks a second sync and asks a refund question with Drive citations. It requires authorized Google access. To reproduce the live question checks, start the Drive server, sync the original sample folder, then run `python check_live.py` from another terminal in the same environment. Use `--port` if running on a different local port. The check validates answer phrases, expected source names, Drive origin, the exact expense row on page 1, empty citations for unsupported requests and a combined refund and laptop-loss question. The sample results describe this fixture only.

## Boundaries

This is a local single-user prototype. Bind to loopback only. There is no per-user authorization. Folder-name exclusions are an extra safeguard and cannot enforce access control. Use a dedicated shared folder and service account. Sync before querying after changing folders or permissions. One database serves one corpus. Previously indexed text stays on disk until replaced or removed. Use a separate working directory for each trust boundary.

Scans require OCR before ingestion. The upload limit is 12 MiB per file and PDFs are limited to 250 pages. POST /sync-drive waits for completion. The query path rebuilds the in-memory FAISS index per question, suitable for small folders. Native document export is subject to Drive limits. Text filters cannot prevent every malicious instruction. Check source passages before relying on answers.
