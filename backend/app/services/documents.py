import csv
import io
import json
import math
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import PureWindowsPath
from typing import BinaryIO
from uuid import uuid4

import fitz
from docx import Document as WordDocument
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.storage.local import LocalFileStorage, StorageArea, StorageError

MAX_EXTRACTED_TEXT_CHARS = 5_000_000
MAX_DATASET_ROWS = 100_000
MAX_DATASET_COLUMNS = 500
MAX_DATASET_SHEETS = 50
MAX_DATASET_CELLS = 2_000_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 250_000_000
CHUNK_SIZE = 2_000
CHUNK_OVERLAP = 200


class DocumentProcessingError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProcessedDocument:
    artifact_key: str
    metadata: dict[str, object]


@dataclass
class _ColumnProfiler:
    type_counts: dict[str, int] = field(default_factory=dict)
    missing_values: int = 0
    numeric_count: int = 0
    numeric_min: float | None = None
    numeric_max: float | None = None
    numeric_mean: float = 0
    numeric_m2: float = 0
    date_min: str | None = None
    date_max: str | None = None
    true_count: int = 0
    false_count: int = 0
    text_min_length: int | None = None
    text_max_length: int = 0
    text_length_total: int = 0

    def add(self, value: object) -> None:
        kind, parsed = _classify_cell(value)
        if kind == "missing":
            self.missing_values += 1
            return
        self.type_counts[kind] = self.type_counts.get(kind, 0) + 1
        if kind in {"integer", "number"}:
            numeric_value = float(parsed)
            self.numeric_count += 1
            self.numeric_min = (
                numeric_value
                if self.numeric_min is None
                else min(self.numeric_min, numeric_value)
            )
            self.numeric_max = (
                numeric_value
                if self.numeric_max is None
                else max(self.numeric_max, numeric_value)
            )
            delta = numeric_value - self.numeric_mean
            self.numeric_mean += delta / self.numeric_count
            self.numeric_m2 += delta * (numeric_value - self.numeric_mean)
        elif kind == "date":
            date_value = str(parsed)
            self.date_min = date_value if self.date_min is None else min(self.date_min, date_value)
            self.date_max = date_value if self.date_max is None else max(self.date_max, date_value)
        elif kind == "boolean":
            if parsed:
                self.true_count += 1
            else:
                self.false_count += 1
        elif kind == "text":
            text_length = len(str(parsed))
            self.text_min_length = (
                text_length
                if self.text_min_length is None
                else min(self.text_min_length, text_length)
            )
            self.text_max_length = max(self.text_max_length, text_length)
            self.text_length_total += text_length

    def summary(self, name: str, row_count: int) -> dict[str, object]:
        kinds = set(self.type_counts)
        if not kinds:
            detected_type = "empty"
        elif kinds <= {"integer", "number"}:
            detected_type = "integer" if kinds == {"integer"} else "number"
        else:
            detected_type = next(iter(kinds)) if len(kinds) == 1 else "mixed"

        statistics: dict[str, int | float | str] = {}
        if detected_type in {"integer", "number"}:
            statistics = {
                "count": self.numeric_count,
                "min": self.numeric_min or 0,
                "max": self.numeric_max or 0,
                "mean": round(self.numeric_mean, 6),
                "standard_deviation": round(
                    math.sqrt(self.numeric_m2 / self.numeric_count), 6
                ),
            }
        elif detected_type == "date":
            statistics = {"min": self.date_min or "", "max": self.date_max or ""}
        elif detected_type == "boolean":
            statistics = {
                "true_count": self.true_count,
                "false_count": self.false_count,
            }
        elif detected_type == "text":
            statistics = {
                "min_length": self.text_min_length or 0,
                "max_length": self.text_max_length,
                "mean_length": round(
                    self.text_length_total / sum(self.type_counts.values()), 6
                ),
            }

        non_empty_values = sum(self.type_counts.values())
        return {
            "name": name[:256],
            "detected_type": detected_type,
            "type_counts": dict(sorted(self.type_counts.items())),
            "non_empty_values": non_empty_values,
            "missing_values": self.missing_values,
            "missing_percentage": round(
                self.missing_values / row_count * 100, 2
            )
            if row_count
            else 0,
            "statistics": statistics,
        }


def _classify_cell(value: object) -> tuple[str, object]:
    if value is None:
        return "missing", None
    if isinstance(value, bool):
        return "boolean", value
    if isinstance(value, int):
        try:
            if math.isfinite(float(value)):
                return "integer", value
        except OverflowError:
            pass
        return "text", str(value)
    if isinstance(value, (float, Decimal)):
        try:
            number = float(value)
        except (OverflowError, ValueError):
            return "text", str(value)
        if math.isfinite(number):
            return ("integer" if number.is_integer() else "number"), number
        return "text", str(value)
    if isinstance(value, (datetime, date, time)):
        return "date", value.isoformat()

    text = str(value).strip()
    if not text:
        return "missing", None
    lowered = text.lower()
    if lowered in {"true", "false"}:
        return "boolean", lowered == "true"
    try:
        integer = int(text)
    except ValueError:
        integer = None
    if integer is not None:
        try:
            if math.isfinite(float(integer)):
                return "integer", integer
        except OverflowError:
            pass
        return "text", text
    try:
        decimal = Decimal(text)
        number = float(decimal)
    except (InvalidOperation, OverflowError, ValueError):
        number = float("nan")
    if math.isfinite(number):
        return "number", number
    for parser in (datetime.fromisoformat, date.fromisoformat, time.fromisoformat):
        try:
            return "date", parser(text).isoformat()
        except ValueError:
            continue
    return "text", text


def get_document_kind(filename: str) -> tuple[str, str, str]:
    extension = PureWindowsPath(filename).suffix.lower()
    supported: dict[str, tuple[str, str]] = {
        ".pdf": ("DOCUMENT", "application/pdf"),
        ".docx": (
            "DOCUMENT",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ".txt": ("DOCUMENT", "text/plain"),
        ".md": ("DOCUMENT", "text/markdown"),
        ".csv": ("DATASET", "text/csv"),
        ".xlsx": (
            "DATASET",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    }
    if extension not in supported:
        raise DocumentProcessingError("This file type is not supported")
    category, mime_type = supported[extension]
    return extension, category, mime_type


def validate_upload(
    source: BinaryIO,
    extension: str,
    declared_mime_type: str | None,
    expected_mime_type: str,
) -> None:
    accepted_mime_types = {expected_mime_type, "application/octet-stream"}
    if extension in {".txt", ".md", ".csv"}:
        accepted_mime_types.add("text/plain")
    if declared_mime_type and declared_mime_type.lower() not in accepted_mime_types:
        raise DocumentProcessingError("The uploaded content type does not match the file type")
    source.seek(0)
    signature = source.read(8)
    source.seek(0)
    if extension == ".pdf" and not signature.startswith(b"%PDF-"):
        raise DocumentProcessingError("The uploaded PDF file is invalid")
    if extension in {".docx", ".xlsx"}:
        if not signature.startswith(b"PK"):
            raise DocumentProcessingError("The uploaded office document is invalid")
        try:
            with zipfile.ZipFile(source) as archive:
                entries = archive.infolist()
                expanded_size = sum(entry.file_size for entry in entries)
                if (
                    len(entries) > 10_000
                    or expanded_size > MAX_ARCHIVE_UNCOMPRESSED_BYTES
                    or any(
                        entry.compress_size > 0
                        and entry.file_size / entry.compress_size > 1_000
                        for entry in entries
                    )
                ):
                    raise DocumentProcessingError("The uploaded archive exceeds safe processing limits")
                required = (
                    {"word/document.xml"}
                    if extension == ".docx"
                    else {"xl/workbook.xml"}
                )
                if not required.issubset(archive.namelist()):
                    raise DocumentProcessingError("The uploaded office document is invalid")
        except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
            raise DocumentProcessingError("The uploaded office document is invalid") from exc
    source.seek(0)


def process_document(
    storage: LocalFileStorage,
    storage_key: str,
    extension: str,
    category: str,
    source_metadata: dict[str, object] | None = None,
) -> ProcessedDocument:
    try:
        if category == "DATASET":
            metadata = _process_dataset(storage, storage_key, extension)
            artifact: dict[str, object] = {
                "kind": "dataset_summary",
                "metadata": metadata,
            }
        else:
            chunks, extracted_chars = _extract_chunks(
                storage,
                storage_key,
                extension,
                source_metadata=source_metadata,
            )
            if source_metadata:
                chunk_source_metadata = {
                    key: value
                    for key, value in source_metadata.items()
                    if not key.startswith("_")
                }
                for chunk in chunks:
                    chunk_source = chunk.get("source")
                    chunk["source"] = {
                        **chunk_source_metadata,
                        **(
                            chunk_source
                            if isinstance(chunk_source, dict)
                            else {}
                        ),
                    }
            metadata: dict[str, object] = {
                "chunk_count": len(chunks),
                "extracted_characters": extracted_chars,
            }
            if source_metadata:
                metadata["source"] = source_metadata
            artifact = {"kind": "document_chunks", "chunks": chunks}
        artifact_bytes = json.dumps(
            artifact, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(artifact_bytes) > storage.max_file_size_bytes:
            raise DocumentProcessingError("Processed output exceeds the configured storage limit")
        artifact_key = f"{uuid4()}.json"
        storage.save(artifact_key, artifact_bytes, StorageArea.PROCESSED_ARTIFACTS)
        return ProcessedDocument(artifact_key=artifact_key, metadata=metadata)
    except DocumentProcessingError:
        raise
    except (
        OSError,
        UnicodeError,
        csv.Error,
        ValueError,
        zipfile.BadZipFile,
        InvalidFileException,
        fitz.FileDataError,
        fitz.EmptyFileError,
    ) as exc:
        raise DocumentProcessingError("The file could not be processed") from exc
    except StorageError as exc:
        raise DocumentProcessingError("Processed output could not be stored") from exc


def _extract_chunks(
    storage: LocalFileStorage,
    storage_key: str,
    extension: str,
    source_metadata: dict[str, object] | None = None,
) -> tuple[list[dict[str, object]], int]:
    sections: list[tuple[str, dict[str, int | str]]] = []
    total_characters = 0

    def add_section(text: str, provenance: dict[str, int | str]) -> None:
        nonlocal total_characters
        total_characters += len(text)
        if total_characters > MAX_EXTRACTED_TEXT_CHARS:
            raise DocumentProcessingError("Extracted text exceeds safe processing limits")
        sections.append((text, provenance))

    with storage.open_read(storage_key) as source:
        if extension in {".txt", ".md"}:
            text = source.read(MAX_EXTRACTED_TEXT_CHARS + 1).decode("utf-8-sig")
            source_type = (
                source_metadata.get("source_type")
                if source_metadata is not None
                else None
            )
            if source_type == "github_repository":
                raw_sections = source_metadata.get("_file_sections")
                if not isinstance(raw_sections, list) or not raw_sections:
                    raise DocumentProcessingError(
                        "The GitHub repository source has no file provenance"
                    )
                for item in raw_sections:
                    if not isinstance(item, dict):
                        raise DocumentProcessingError(
                            "The GitHub repository source has invalid file provenance"
                        )
                    path = item.get("path")
                    start = item.get("start")
                    end = item.get("end")
                    if (
                        not isinstance(path, str)
                        or not isinstance(start, int)
                        or not isinstance(end, int)
                        or start < 0
                        or end < start
                        or end > len(text)
                    ):
                        raise DocumentProcessingError(
                            "The GitHub repository source has invalid file provenance"
                        )
                    add_section(
                        text[start:end],
                        {"source": "github_file", "path": path},
                    )
            elif source_type == "youtube_transcript":
                add_section(text, {"source": "youtube_transcript"})
            else:
                add_section(text, {"source": "text_file"})
        elif extension == ".pdf":
            document = fitz.open(stream=source.read(), filetype="pdf")
            try:
                if document.is_encrypted or document.page_count > 500:
                    raise DocumentProcessingError(
                        "The PDF is encrypted or exceeds safe page limits"
                    )
                for page_number, page in enumerate(document, start=1):
                    add_section(
                        page.get_text(),
                        {"source": "pdf_page", "page": page_number},
                    )
            finally:
                document.close()
        elif extension == ".docx":
            document = WordDocument(source)
            for index, paragraph in enumerate(document.paragraphs, start=1):
                if paragraph.text.strip():
                    add_section(
                        paragraph.text,
                        {"source": "docx_paragraph", "paragraph": index},
                    )
            for table_index, table in enumerate(document.tables, start=1):
                for row_index, row in enumerate(table.rows, start=1):
                    add_section(
                        " | ".join(cell.text for cell in row.cells),
                        {
                            "source": "docx_table_row",
                            "table": table_index,
                            "row": row_index,
                        },
                    )
        else:
            raise DocumentProcessingError("This document format cannot be processed")

    if total_characters == 0:
        raise DocumentProcessingError("No readable text was found in the document")

    chunks: list[dict[str, object]] = []
    for section_text, provenance in sections:
        start = 0
        while start < len(section_text):
            end = min(start + CHUNK_SIZE, len(section_text))
            chunk_text = section_text[start:end].strip()
            if chunk_text:
                chunks.append(
                    {
                        "index": len(chunks),
                        "text": chunk_text,
                        "source": provenance,
                        "start": start,
                        "end": end,
                    }
                )
            if end == len(section_text):
                break
            start = end - CHUNK_OVERLAP
    if not chunks:
        raise DocumentProcessingError("No readable text was found in the document")
    return chunks, total_characters


def _process_dataset(
    storage: LocalFileStorage, storage_key: str, extension: str
) -> dict[str, object]:
    if extension == ".csv":
        with storage.open_read(storage_key) as source:
            text_source = io.TextIOWrapper(source, encoding="utf-8-sig", newline="")
            try:
                reader = csv.reader(text_source)
                headers = next(reader, None)
                if not headers or len(headers) > MAX_DATASET_COLUMNS:
                    raise DocumentProcessingError("The dataset has invalid column headers")
                if any(not header.strip() for header in headers):
                    raise DocumentProcessingError("The dataset contains an empty column header")
                row_count = 0
                total_cells = 0
                profilers = [_ColumnProfiler() for _ in headers]
                for row_count, row in enumerate(reader, start=1):
                    if row_count > MAX_DATASET_ROWS:
                        raise DocumentProcessingError("The dataset exceeds safe row limits")
                    total_cells += len(headers)
                    if total_cells > MAX_DATASET_CELLS:
                        raise DocumentProcessingError("The dataset exceeds safe cell limits")
                    if len(row) > MAX_DATASET_COLUMNS or len(row) > len(headers):
                        raise DocumentProcessingError("The dataset exceeds safe column limits")
                    if any(len(value) > 100_000 for value in row):
                        raise DocumentProcessingError("The dataset contains an oversized cell")
                    for index, profiler in enumerate(profilers):
                        profiler.add(row[index] if index < len(row) else None)
            finally:
                text_source.detach()
        return {
            "format": "csv",
            "row_count": row_count,
            "column_count": len(headers),
            "columns": [profiler.summary(name.strip(), row_count) for name, profiler in zip(headers, profilers)],
        }

    if extension != ".xlsx":
        raise DocumentProcessingError("This dataset format cannot be processed")
    with storage.open_read(storage_key) as source:
        workbook = load_workbook(source, read_only=True, data_only=True)
        try:
            if len(workbook.worksheets) > MAX_DATASET_SHEETS:
                raise DocumentProcessingError("The workbook exceeds safe sheet limits")
            summaries: list[dict[str, object]] = []
            total_rows = 0
            total_cells = 0
            for worksheet in workbook.worksheets:
                rows = worksheet.iter_rows(values_only=True)
                headers_row = next(rows, None)
                if headers_row is None:
                    summaries.append(
                        {
                            "name": worksheet.title[:128],
                            "row_count": 0,
                            "column_count": 0,
                            "columns": [],
                        }
                    )
                    continue
                headers = list(headers_row)
                if len(headers) > MAX_DATASET_COLUMNS:
                    raise DocumentProcessingError("The workbook exceeds safe column limits")
                headers = [str(value).strip() if value is not None else "" for value in headers]
                if any(not header for header in headers):
                    raise DocumentProcessingError("The workbook contains an empty column header")
                row_count = 0
                profilers = [_ColumnProfiler() for _ in headers]
                for row_count, row in enumerate(rows, start=1):
                    total_rows += 1
                    total_cells += len(headers)
                    if total_rows > MAX_DATASET_ROWS:
                        raise DocumentProcessingError("The workbook exceeds safe row limits")
                    if total_cells > MAX_DATASET_CELLS:
                        raise DocumentProcessingError("The workbook exceeds safe cell limits")
                    if len(row) > MAX_DATASET_COLUMNS:
                        raise DocumentProcessingError("The workbook exceeds safe column limits")
                    for index, value in enumerate(row):
                        if value is not None and len(str(value)) > 100_000:
                            raise DocumentProcessingError("The workbook contains an oversized cell")
                    for index, profiler in enumerate(profilers):
                        profiler.add(row[index] if index < len(row) else None)
                summaries.append(
                    {
                        "name": worksheet.title[:128],
                        "row_count": row_count,
                        "column_count": len(headers),
                        "columns": [
                            profiler.summary(name, row_count)
                            for name, profiler in zip(headers, profilers)
                        ],
                    }
                )
        finally:
            workbook.close()
    return {"format": "xlsx", "row_count": total_rows, "sheets": summaries}


def read_processed_artifact(storage: LocalFileStorage, artifact_key: str) -> dict:
    try:
        content = storage.retrieve(artifact_key, StorageArea.PROCESSED_ARTIFACTS)
        result = json.loads(content)
    except (StorageError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DocumentProcessingError("Processed document content is unavailable") from exc
    if not isinstance(result, dict):
        raise DocumentProcessingError("Processed document content is invalid")
    return result
