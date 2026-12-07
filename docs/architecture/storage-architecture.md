# Storage Architecture

## Separation of storage systems

- PostgreSQL stores relational application data.
- Qdrant stores vectors when later phases define their schemas.
- Local file storage stores originals and processed artifacts independently of both databases.

The Knowledge Base accepts bounded PDF, DOCX, TXT, MD, CSV, and XLSX uploads. Text documents are extracted into provenance-aware chunks; datasets receive bounded metadata summaries. This is not a vector retrieval or RAG pipeline.

## Local file storage

`LocalFileStorage` is a backend service abstraction configured with `FILE_STORAGE_ROOT` and `MAX_UPLOAD_FILE_SIZE_BYTES`. It creates these separate directories under the configured root:

```text
<FILE_STORAGE_ROOT>/
├── original_uploads/
└── processed_artifacts/
```

The local development default is `./data` and the default size limit is 52,428,800 bytes (50 MiB). The API distinguishes the two storage areas using `StorageArea`. Save, retrieve, exists, and delete operations use relative POSIX keys. Absolute paths, empty path components, `.`/`..`, backslashes, and resolved paths escaping the selected area are rejected.

Uploads use generated keys and are streamed into a temporary file before finalization. The storage layer computes SHA-256 while enforcing its byte limit and provides a bounded read stream. Processed JSON artifacts are written separately. The API enforces authentication and owner-scoped access before reading or deleting content. The abstraction raises `StorageError` for I/O and path validation failures, and `StorageFileNotFoundError` for missing files.

File processing has explicit safety bounds: a 50 MiB default upload limit, five million extracted text characters, 500 PDF pages, 250 MB expanded office archives, 100,000 dataset rows, 500 columns, 50 workbook sheets, and two million cells. The multipart request may contain up to 1 MiB of framing overhead beyond the configured file limit. Adjust the upload byte limit with `MAX_UPLOAD_FILE_SIZE_BYTES`; parser safety limits are fixed in the backend processor. There is no malware scanning or OCR in this phase.

## Compose persistence

The backend container mounts the named `backend_storage` volume at `/app/storage`; PostgreSQL and Qdrant use their own named volumes. Database/vector data directories are never Windows bind mounts. `docker compose down` preserves named volumes. Removing volumes with `docker compose down -v` permanently deletes their persisted data.

Local generated data and upload/artifact directories are excluded by `.gitignore`.
