# Documents and Knowledge Base

The Knowledge Base provides authenticated, owner-scoped file records and
reusable decision attachments. Uploaded originals and processed JSON artifacts
are persisted under `FILE_STORAGE_ROOT`; Compose stores them in the existing
`backend_storage` named volume. PostgreSQL stores document metadata,
processing outcomes, and decision associations. Supported text documents can
be indexed with the configured Ollama embedding model and retrieved through
Qdrant using owner and decision-attachment filters.

## Supported files

| Extension | Category | Processing |
| --- | --- | --- |
| PDF, DOCX, TXT, MD | Document | Text extraction into chunks with source/page/paragraph provenance |
| CSV, XLSX | Dataset | Bounded row/column summaries with detected column types, non-empty and missing-value counts, missing percentages, and descriptive statistics; XLSX is profiled per sheet and cell values are not copied into summaries |

Uploads use generated storage keys, not client filenames. The original filename is retained only as display metadata. The API enforces the configured `MAX_UPLOAD_FILE_SIZE_BYTES` while streaming to a temporary file and atomically finalizing the stored original. Content type, extension, signatures, office archive contents, decompressed archive sizes, and parser limits are checked. Empty, malformed, unsupported, or oversized files are rejected or marked failed with a safe explanation. Failed processing can be retried from the Knowledge Base page.

Extraction is deliberately bounded: extracted document text is capped at five million characters; PDFs are capped at 500 pages; office archives at 250 MB expanded size; datasets at 100,000 total rows, 500 columns, 50 workbook sheets, and two million cells. The multipart request is also bounded to the configured upload limit plus 1 MiB of multipart overhead. Values from uploaded documents can be sensitive; access to originals and processed chunks is authenticated and scoped to the owning user.

## API

- `POST /api/v1/knowledge-documents` — multipart upload under field `file`.
- `GET /api/v1/knowledge-documents` — current user's documents.
- `GET /api/v1/knowledge-documents/{id}` — metadata.
- `GET /api/v1/knowledge-documents/{id}/download` — original file.
- `GET /api/v1/knowledge-documents/{id}/processed` — extracted chunks or dataset summary.
- `POST /api/v1/knowledge-documents/{id}/retry` — retry a failed or not-yet-processed file.
- `DELETE /api/v1/knowledge-documents/{id}` — delete metadata and stored files; attached documents must first be detached.
- `GET /api/v1/decisions/{decision_id}/documents` — list attachments.
- `POST /api/v1/decisions/{decision_id}/documents` — attach a processed document using `{ "document_id": "..." }`.
- `DELETE /api/v1/decisions/{decision_id}/documents/{document_id}` — detach from a draft.

Ownership always comes from the authenticated user, never a request-supplied owner ID. A document can be attached to multiple decisions owned by the same user. Attach/detach is rejected after submission, and deleting an attached document is rejected. Inaccessible records return 404. Original filenames, sizes, hashes, extraction metadata, and processing state are returned; internal storage keys and filesystem paths are not.

## Evidence indexing and access

Ready text documents can be indexed through the intelligence API after
processing. Indexing uses BGE-M3 through Ollama and stores provenance-bearing
chunks in the existing Qdrant collection. Retrieval is limited to the
authenticated owner's documents attached to the requested decision. Detaching
or deleting documents synchronizes vector removal; CSV/XLSX datasets remain in
the deterministic analysis path and are not indexed as prose.

## Migrations and tests

Revision `0005_knowledge_documents` follows `0004_problem_understanding` and adds `knowledge_documents` and `decision_documents` with owner, decision, and document foreign keys. Apply it without resetting data:

```powershell
docker compose exec -T backend uv run alembic upgrade head
```

From `backend/`, run:

```powershell
uv run pytest -q
```

From `frontend/`, run:

```powershell
npm test
npm run build
```

Live integration checks use the configured PostgreSQL and Qdrant Compose services. Do not remove Docker volumes when applying migrations or testing. Upload protections and owner scoping remain in force for indexing, retrieval, and deletion. This application does not implement malware scanning or OCR.

## Sub-phase 1.8.1 verification

Live browser verification used temporary accounts and files only:

- `quarterly-metrics.csv` uploaded in the Knowledge Base UI and processed as 3 rows by 5 columns. The UI showed text, integer, number, boolean, and date types; missing values and percentages; and numeric, boolean, date-range, and text-length statistics. The summary remained correct after a page reload.
- `planning-workbook.xlsx` uploaded as a workbook, not text. The UI independently showed `Financials` and `Schedule` (2 rows by 3 columns each), their column types, missing values, and statistics. The summaries remained available after reload.
- The UI's Download Original action fetched `original-note.txt` (HTTP 200, `text/plain`, 92 bytes), created a browser Blob, and clicked an anchor with `download="original-note.txt"`. The Blob SHA-256, `627f691869da7c6c77b294ad54a0efe577b939024ac615e80ba798a86797b5d2`, matched the uploaded source file. The browser harness did not emit Playwright's native download event, so the browser Blob and anchor were inspected as the verifiable alternative; no separate saved-download event is claimed.
- A transient 404 was traced to the processed-details query sharing the document-list query-key prefix. Deleting an expanded document invalidated that query and caused a redundant follow-up request after deletion. The processed-details key is now isolated, and its cache is removed after list refresh. A regression test and a fresh browser delete journey confirmed the delete returned 204 with no follow-up processed-details request or HTTP/console error in the browser event capture. The browser harness separately emitted a post-journey `net::ERR_ABORTED` notice for that DELETE; the captured response and backend access log both show 204.

Verification results:

| Check | Result |
| --- | --- |
| Backend suite (`uv run pytest -q`) | 50 passed, 5 skipped |
| Live PostgreSQL/Qdrant integration suites | 11 passed |
| Frontend suite (`npm test`) | 22 passed |
| Frontend production build (`npm run build`) | Passed, including `tsc -b` |
| Alembic current revision | `0005_knowledge_documents` (head) |
| Alembic schema check (`uv run alembic check`) | No new upgrade operations |
| Compose configuration (`docker compose config --quiet`) | Valid |
| Services | Backend infrastructure health reported backend/PostgreSQL/Qdrant healthy; frontend and backend HTTP checks returned 200; PostgreSQL and Qdrant containers were healthy |
| Temporary data | Two temporary accounts and their test records were removed after owner checks; no test decisions or attachments remained. The first account's three original files and three processed artifacts were individually verified absent. Named Compose volumes were preserved. |

The five skips in the regular backend run are environment-gated integration tests; the live PostgreSQL and Qdrant suites were run separately with the existing local Compose configuration. The backend test run reports an existing Starlette/httpx deprecation warning. The live Qdrant test process also emitted a shutdown-time logging error from its compatibility-check background thread after all 11 tests passed; the process exited successfully.
