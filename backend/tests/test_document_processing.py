import json
from datetime import date
from io import BytesIO
from pathlib import Path

import fitz
from docx import Document
from openpyxl import Workbook

from app.services.documents import process_document
from app.storage.local import LocalFileStorage, StorageArea


def _process(
    storage: LocalFileStorage,
    filename: str,
    content: bytes,
    category: str,
) -> dict:
    key = f"test/{filename}"
    storage.save(key, content)
    processed = process_document(
        storage,
        key,
        Path(filename).suffix,
        category,
    )
    return storage.retrieve(
        processed.artifact_key,
        StorageArea.PROCESSED_ARTIFACTS,
    )


def test_extracts_supported_document_formats_with_provenance(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=1024 * 1024)

    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "A PDF source statement.")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    word = Document()
    word.add_paragraph("A DOCX source statement.")
    docx_buffer = BytesIO()
    word.save(docx_buffer)

    for filename, content in (
        ("report.pdf", pdf_bytes),
        ("report.docx", docx_buffer.getvalue()),
        ("notes.md", b"# Notes\nA Markdown source statement."),
    ):
        artifact_bytes = _process(storage, filename, content, "DOCUMENT")
        artifact = json.loads(artifact_bytes)
        assert artifact["kind"] == "document_chunks"
        assert artifact["chunks"]
        assert artifact["chunks"][0]["source"]["source"] in {
            "pdf_page",
            "docx_paragraph",
            "text_file",
        }


def test_summarizes_xlsx_without_copying_dataset_values(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=1024 * 1024)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Forecast"
    sheet.append(["region", "revenue"])
    sheet.append(["West", 120])
    sheet.append(["East", 80])
    buffer = BytesIO()
    workbook.save(buffer)

    artifact = json.loads(_process(storage, "forecast.xlsx", buffer.getvalue(), "DATASET"))
    assert artifact["kind"] == "dataset_summary"
    assert artifact["metadata"]["sheets"][0]["row_count"] == 2
    assert "West" not in str(artifact)


def test_profiles_csv_types_missing_values_and_descriptive_statistics(
    tmp_path: Path,
) -> None:
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=1024 * 1024)
    original = (
        b"product,quantity,rate,active,launch_date\n"
        b"alpha,10,0.5,true,2026-01-01\n"
        b"beta,20,,false,2026-01-02\n"
        b"gamma,30,1.5,true,\n"
    )
    storage.save("profile.csv", original)
    processed = process_document(storage, "profile.csv", ".csv", "DATASET")
    artifact = json.loads(
        storage.retrieve(processed.artifact_key, StorageArea.PROCESSED_ARTIFACTS)
    )
    metadata = artifact["metadata"]
    columns = {column["name"]: column for column in metadata["columns"]}

    assert metadata["row_count"] == 3
    assert metadata["column_count"] == 5
    assert columns["product"]["detected_type"] == "text"
    assert columns["quantity"]["detected_type"] == "integer"
    assert columns["quantity"]["statistics"]["mean"] == 20
    assert columns["quantity"]["statistics"]["min"] == 10
    assert columns["quantity"]["statistics"]["max"] == 30
    assert columns["rate"]["detected_type"] == "number"
    assert columns["rate"]["missing_values"] == 1
    assert columns["rate"]["missing_percentage"] == 33.33
    assert columns["active"]["detected_type"] == "boolean"
    assert columns["active"]["statistics"] == {"true_count": 2, "false_count": 1}
    assert columns["launch_date"]["detected_type"] == "date"
    assert columns["launch_date"]["missing_values"] == 1
    assert storage.retrieve("profile.csv") == original


def test_profiles_multiple_xlsx_sheets_independently(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "storage", max_file_size_bytes=1024 * 1024)
    workbook = Workbook()
    financials = workbook.active
    financials.title = "Financials"
    financials.append(["department", "budget", "approved"])
    financials.append(["Research", 1250, True])
    financials.append(["Operations", 900, None])
    schedule = workbook.create_sheet("Schedule")
    schedule.append(["milestone", "days", "due_date"])
    schedule.append(["Pilot", 14, date(2026, 2, 1)])
    schedule.append(["Launch", 21, date(2026, 3, 1)])
    workbook.create_sheet("Empty")
    buffer = BytesIO()
    workbook.save(buffer)
    original = buffer.getvalue()
    storage.save("plans.xlsx", original)

    processed = process_document(storage, "plans.xlsx", ".xlsx", "DATASET")
    artifact = json.loads(
        storage.retrieve(processed.artifact_key, StorageArea.PROCESSED_ARTIFACTS)
    )
    metadata = artifact["metadata"]
    sheets = {sheet["name"]: sheet for sheet in metadata["sheets"]}
    financial_columns = {
        column["name"]: column for column in sheets["Financials"]["columns"]
    }
    schedule_columns = {
        column["name"]: column for column in sheets["Schedule"]["columns"]
    }

    assert metadata["row_count"] == 4
    assert sheets["Financials"]["row_count"] == 2
    assert sheets["Financials"]["column_count"] == 3
    assert financial_columns["budget"]["detected_type"] == "integer"
    assert financial_columns["budget"]["statistics"]["mean"] == 1075
    assert financial_columns["approved"]["missing_values"] == 1
    assert financial_columns["approved"]["detected_type"] == "boolean"
    assert sheets["Schedule"]["row_count"] == 2
    assert sheets["Schedule"]["column_count"] == 3
    assert schedule_columns["milestone"]["detected_type"] == "text"
    assert schedule_columns["days"]["detected_type"] == "integer"
    assert schedule_columns["due_date"]["detected_type"] == "date"
    assert sheets["Empty"]["row_count"] == 0
    assert sheets["Empty"]["column_count"] == 0
    assert storage.retrieve("plans.xlsx") == original
