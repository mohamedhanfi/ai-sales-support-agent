"""Readers for the supported ingestion formats: xlsx, csv, json."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import openpyxl


def read_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_csv_rows(path: Path | str) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return [
            {str(key).strip(): value for key, value in row.items() if key is not None}
            for row in reader
            if any(
                value is not None and str(value).strip()
                for value in row.values()
            )
        ]


def read_xlsx_rows(
    path: Path | str,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    """Read a sheet as a list of dictionaries.

    The first non-empty row is the header. Fully empty rows are skipped.
    """

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        worksheet = workbook[sheet] if sheet else workbook.worksheets[0]
        rows = list(worksheet.iter_rows(values_only=True))
    finally:
        workbook.close()

    if not rows:
        return []

    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if any(cell is not None and str(cell).strip() for cell in row)
        ),
        None,
    )
    if header_index is None:
        return []

    header = [str(cell).strip() if cell is not None else "" for cell in rows[header_index]]
    result: list[dict[str, Any]] = []
    for row in rows[header_index + 1 :]:
        if not any(cell is not None and str(cell).strip() for cell in row):
            continue
        result.append(
            {
                header[index]: row[index] if index < len(row) else None
                for index in range(len(header))
                if header[index]
            }
        )
    return result


def read_rows(path: Path | str, sheet: str | None = None) -> list[dict[str, Any]]:
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        return read_csv_rows(path)
    if suffix in {".xlsx", ".xlsm"}:
        return read_xlsx_rows(path, sheet=sheet)
    raise ValueError(f"unsupported tabular format: {suffix}")


__all__ = ["read_csv_rows", "read_json", "read_rows", "read_xlsx_rows"]
