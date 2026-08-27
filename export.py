"""Export placemark records to Excel."""

from __future__ import annotations

from typing import Iterable

from openpyxl import Workbook

from kmz_parser import PlacemarkRecord, STANDARD_COLUMNS


def extended_data_keys(records: Iterable[PlacemarkRecord]) -> list[str]:
    """Return sorted unique ExtendedData keys across placemark records.

    Args:
        records: Placemark records to scan.

    Returns:
        list[str]: Sorted unique extended-data field names.
    """
    keys: set[str] = set()
    for record in records:
        keys.update(record.extended_data.keys())
    return sorted(keys)


def record_to_row(record: PlacemarkRecord, columns: list[str]) -> list[str | float | None]:
    """Build a spreadsheet row for one placemark and selected columns.

    Args:
        record: Placemark export record.
        columns: Column names to include, in order.

    Returns:
        list: Cell values aligned with ``columns``.
    """
    row: list[str | float | None] = []
    for column in columns:
        if column in STANDARD_COLUMNS:
            row.append(getattr(record, column))
        else:
            row.append(record.extended_data.get(column, ""))
    return row


def export_to_excel(
    records: list[PlacemarkRecord],
    columns: list[str],
    output_path: str,
) -> None:
    """Write placemark records to an Excel workbook.

    Args:
        records: Placemark rows to export.
        columns: Header names and field order.
        output_path: Destination ``.xlsx`` path.

    Raises:
        ValueError: If ``records`` or ``columns`` is empty.
    """
    if not records:
        raise ValueError("No placemark records to export.")
    if not columns:
        raise ValueError("No columns selected for export.")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Placemarks"
    sheet.append(list(columns))

    for record in records:
        sheet.append(record_to_row(record, columns))

    workbook.save(output_path)
