# Nimbus · Google Drive document Q&A

Ask questions across a Google Drive folder using FastAPI, FAISS and local Ollama models. Every supported answer includes filenames and the passages supplied to the model. The Drive connector only reads files. A separate local adapter runs the same pipeline on the supplied fictional Nimbus Retail dataset.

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
2. Share only the intended test folder with the service account's client email as Viewer. For the sample, upload the contents of drive_upload with the folder hierarchy intact. Convert the two DOCX files to Google Docs to exercise native export. Keep only one copy of each policy in the test folder.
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
{"answer":"Hotel INR 6400.","sources":["Travel_Expense_Policy.pdf"]}
```

The second question was “What is the hotel limit for grade G7 in a Tier 2 city?” Asking about the CEO's salary or stock options returned an empty source list and “I couldn't find that in the indexed documents.”

## Architecture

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

## Boundaries

This is a local single-user prototype. Bind to loopback only. There is no per-user authorization. Folder-name exclusions are an extra safeguard and cannot enforce access control. Use a dedicated shared folder and service account. Sync before querying after changing folders or permissions. One database serves one corpus. Previously indexed text stays on disk until replaced or removed. Use a separate working directory for each trust boundary.

Scans require OCR before ingestion. The upload limit is 12 MiB per file and PDFs are limited to 250 pages. The sync runs synchronously and rebuilds the in-memory FAISS index per question, suitable for small folders. Native document export is subject to Drive limits. Text filters cannot prevent every malicious instruction. Check source passages before relying on answers.
