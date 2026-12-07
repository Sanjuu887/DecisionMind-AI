from __future__ import annotations

import csv
import io
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Iterable

from openpyxl import load_workbook


@dataclass(frozen=True)
class DatasetAnalysis:
    document_name: str
    format: str
    row_count: int
    column_count: int
    missing_values: int
    duplicate_rows: int
    columns: list[dict[str, object]]
    warnings: list[str]

    def model_payload(self) -> dict[str, object]:
        return {
            "document_name": self.document_name,
            "format": self.format,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "missing_values": self.missing_values,
            "duplicate_rows": self.duplicate_rows,
            "columns": self.columns,
            "warnings": self.warnings,
        }


def analyze_csv_bytes(filename: str, content: bytes) -> DatasetAnalysis:
    text = content.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    headers = next(reader, None)
    if not headers:
        return DatasetAnalysis(filename, "csv", 0, 0, 0, 0, [], ["The CSV has no header row."])
    rows = [row for row in reader]
    return _analyze_rows(filename, "csv", headers, rows)


def analyze_xlsx_bytes(filename: str, content: bytes) -> DatasetAnalysis:
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        sheets = []
        total_rows = 0
        total_missing = 0
        duplicate_rows = 0
        warnings: list[str] = []
        for sheet in workbook.worksheets:
            rows_iter = sheet.iter_rows(values_only=True)
            headers_row = next(rows_iter, None)
            if headers_row is None:
                warnings.append(f"Sheet '{sheet.title}' is empty.")
                continue
            headers = [str(value).strip() if value is not None else "" for value in headers_row]
            rows = [list(row) for row in rows_iter]
            analysis = _analyze_rows(filename, f"xlsx:{sheet.title}", headers, rows)
            sheets.append(analysis.model_payload())
            total_rows += analysis.row_count
            total_missing += analysis.missing_values
            duplicate_rows += analysis.duplicate_rows
            warnings.extend(analysis.warnings)
        columns = []
        for sheet in sheets:
            columns.append(
                {
                    "sheet": sheet["document_name"].split(":", 1)[-1],
                    "columns": sheet["columns"],
                }
            )
        return DatasetAnalysis(
            filename,
            "xlsx",
            total_rows,
            sum(int(sheet["column_count"]) for sheet in sheets),
            total_missing,
            duplicate_rows,
            columns,
            warnings,
        )
    finally:
        workbook.close()


def analyze_uploaded_dataset(filename: str, content: bytes) -> DatasetAnalysis:
    suffix = PureWindowsPath(filename).suffix.lower()
    if suffix == ".csv":
        return analyze_csv_bytes(filename, content)
    if suffix == ".xlsx":
        return analyze_xlsx_bytes(filename, content)
    raise ValueError("Only CSV and XLSX datasets are supported")


def _analyze_rows(
    filename: str,
    format_name: str,
    headers: list[str],
    rows: list[list[object]],
) -> DatasetAnalysis:
    clean_headers = [header if header else f"column_{index + 1}" for index, header in enumerate(headers)]
    missing = 0
    normalized_rows: list[tuple[object, ...]] = []
    for row in rows:
        padded = list(row[: len(clean_headers)]) + [None] * max(
            0, len(clean_headers) - len(row)
        )
        missing += sum(value is None or str(value).strip() == "" for value in padded)
        normalized_rows.append(tuple(padded))

    duplicate_rows = len(normalized_rows) - len(set(normalized_rows))
    column_summaries: list[dict[str, object]] = []
    warnings: list[str] = []
    if not rows:
        warnings.append("The dataset contains no data rows.")

    numeric_columns: dict[str, list[float]] = {}
    numeric_rows: dict[str, list[float | None]] = {}
    for index, name in enumerate(clean_headers):
        values = [row[index] if index < len(row) else None for row in normalized_rows]
        numeric_values: list[float] = []
        row_numeric_values: list[float | None] = []
        text_values: list[str] = []
        for value in values:
            if value is None or str(value).strip() == "":
                row_numeric_values.append(None)
                continue
            try:
                numeric = float(value)
                if math.isfinite(numeric):
                    numeric_values.append(numeric)
                    row_numeric_values.append(numeric)
                    continue
            except (TypeError, ValueError):
                pass
            row_numeric_values.append(None)
            text_values.append(str(value))

        if numeric_values and len(numeric_values) == len([v for v in values if v is not None and str(v).strip()]):
            numeric_columns[name] = numeric_values
            numeric_rows[name] = row_numeric_values
            mean = sum(numeric_values) / len(numeric_values)
            variance = sum((value - mean) ** 2 for value in numeric_values) / len(numeric_values)
            summary: dict[str, object] = {
                "name": name,
                "detected_type": "number",
                "count": len(numeric_values),
                "missing_values": len(values) - len(numeric_values),
                "sum": round(sum(numeric_values), 6),
                "min": min(numeric_values),
                "max": max(numeric_values),
                "mean": round(mean, 6),
                "standard_deviation": round(math.sqrt(max(variance, 0)), 6),
            }
            column_summaries.append(summary)
        else:
            counts = Counter(text_values)
            column_summaries.append(
                {
                    "name": name,
                    "detected_type": "text",
                    "count": len(text_values),
                    "missing_values": len(values) - len(text_values),
                    "categories": [
                        {"value": value, "count": count}
                        for value, count in counts.most_common(20)
                    ],
                }
            )

    correlations: list[dict[str, object]] = []
    numeric_names = list(numeric_columns)
    for left_position, left in enumerate(numeric_names):
        for right in numeric_names[left_position + 1 :]:
            paired_values = [
                (left_value, right_value, row_number)
                for row_number, (left_value, right_value) in enumerate(
                    zip(numeric_rows[left], numeric_rows[right]),
                    start=2,
                )
                if left_value is not None and right_value is not None
            ]
            if len(paired_values) < 2:
                continue
            correlation = _pearson(
                [left_value for left_value, _, _ in paired_values],
                [right_value for _, right_value, _ in paired_values],
            )
            if correlation is not None:
                correlations.append(
                    {
                        "columns": [left, right],
                        "pearson": round(correlation, 6),
                        "pair_count": len(paired_values),
                        "source_row_ranges": _format_row_ranges(
                            [row_number for _, _, row_number in paired_values]
                        ),
                    }
                )
    categorical_indices = [
        index
        for index, name in enumerate(clean_headers)
        if name not in numeric_columns
        and len(
            {
                str(row[index]).strip()
                for row in normalized_rows
                if index < len(row)
                and row[index] is not None
                and str(row[index]).strip()
            }
        )
        <= 20
    ][:5]
    for summary in column_summaries:
        numeric_name = summary["name"]
        if numeric_name not in numeric_columns:
            continue
        numeric_index = clean_headers.index(str(numeric_name))
        grouped_statistics = []
        for group_index in categorical_indices:
            if group_index == numeric_index:
                continue
            groups: dict[str, list[float]] = {}
            group_row_numbers: dict[str, list[int]] = {}
            for row_number, row in enumerate(normalized_rows, start=2):
                group_value = row[group_index]
                numeric_value = row[numeric_index]
                if (
                    group_value is None
                    or not str(group_value).strip()
                    or numeric_value is None
                    or not str(numeric_value).strip()
                ):
                    continue
                try:
                    number = float(numeric_value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(number):
                    normalized_group = str(group_value).strip()
                    groups.setdefault(normalized_group, []).append(number)
                    group_row_numbers.setdefault(normalized_group, []).append(
                        row_number
                    )
            if not groups:
                continue
            grouped_statistics.append(
                {
                    "group_by": clean_headers[group_index],
                    "groups": [
                        {
                            "value": group,
                            "count": len(group_values),
                            "sum": round(sum(group_values), 6),
                            "mean": round(sum(group_values) / len(group_values), 6),
                            "min": min(group_values),
                            "max": max(group_values),
                            "source_row_count": len(group_row_numbers[group]),
                            "source_row_ranges": _format_row_ranges(
                                group_row_numbers[group]
                            ),
                        }
                        for group, group_values in groups.items()
                    ],
                }
            )
        summary["grouped_statistics"] = grouped_statistics
    if correlations:
        for summary in column_summaries:
            summary["correlations"] = [
                item for item in correlations
                if summary["name"] in item["columns"]
            ]
    if duplicate_rows:
        warnings.append(f"{duplicate_rows} duplicate row(s) detected.")
    if missing:
        warnings.append(f"{missing} missing cell(s) detected.")

    return DatasetAnalysis(
        document_name=filename,
        format=format_name,
        row_count=len(rows),
        column_count=len(clean_headers),
        missing_values=missing,
        duplicate_rows=duplicate_rows,
        columns=column_summaries,
        warnings=warnings,
    )


def _format_row_ranges(row_numbers: list[int], max_ranges: int = 128) -> str:
    if not row_numbers:
        return ""
    ranges: list[tuple[int, int]] = []
    start = end = row_numbers[0]
    for row_number in row_numbers[1:]:
        if row_number == end + 1:
            end = row_number
            continue
        ranges.append((start, end))
        start = end = row_number
    ranges.append((start, end))
    formatted = [
        str(start) if start == end else f"{start}-{end}"
        for start, end in ranges[:max_ranges]
    ]
    if len(ranges) > max_ranges:
        formatted.append("...")
    return ",".join(formatted)


def _pearson(left: Iterable[float], right: Iterable[float]) -> float | None:
    left_values = list(left)
    right_values = list(right)
    if len(left_values) != len(right_values) or len(left_values) < 2:
        return None
    left_mean = sum(left_values) / len(left_values)
    right_mean = sum(right_values) / len(right_values)
    numerator = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left_values, right_values)
    )
    left_variance = sum((value - left_mean) ** 2 for value in left_values)
    right_variance = sum((value - right_mean) ** 2 for value in right_values)
    denominator = math.sqrt(left_variance * right_variance)
    if denominator == 0:
        return None
    return numerator / denominator
