"""Bounded, read-only previews of uploaded tabular data.

Only the first bytes of a CSV/TSV file are read and parsed with Python's csv
module. Nothing is executed, inferred or plotted; the full file is always a
download away.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass, field

from research.models import StoredFile

logger = logging.getLogger(__name__)

MAX_PREVIEW_BYTES = 128 * 1024
MAX_ROWS = 12
MAX_COLS = 10
MAX_CELL = 80


@dataclass
class TablePreview:
    header: list[str]
    rows: list[list[str]] = field(default_factory=list)
    total_columns: int = 0
    more_rows: bool = False

    @property
    def more_columns(self) -> bool:
        return self.total_columns > len(self.header)


def _cell(value: str) -> str:
    value = value.replace("\x00", "")
    return value if len(value) <= MAX_CELL else value[: MAX_CELL - 1] + "…"


def csv_preview(stored: StoredFile, storage) -> TablePreview | None:
    if not stored.is_ready or stored.extension not in {"csv", "tsv"}:
        return None
    try:
        with storage.open(stored.key, "rb") as handle:
            raw = handle.read(MAX_PREVIEW_BYTES + 1)
    except Exception:
        logger.warning("Could not open %s for preview", stored.key)
        return None
    truncated_bytes = len(raw) > MAX_PREVIEW_BYTES
    raw = raw[:MAX_PREVIEW_BYTES]
    text = raw.decode("utf-8-sig", errors="replace")
    if truncated_bytes and "\n" in text:
        text = text[: text.rfind("\n")]  # drop a partial last line
    delimiter = "\t" if stored.extension == "tsv" else ","
    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        header = next(reader, None)
        if not header:
            return None
        preview = TablePreview(header=[_cell(h) for h in header[:MAX_COLS]], total_columns=len(header))
        for row in reader:
            if len(preview.rows) >= MAX_ROWS:
                preview.more_rows = True
                break
            preview.total_columns = max(preview.total_columns, len(row))
            cells = [_cell(c) for c in row[:MAX_COLS]]
            cells += [""] * (len(preview.header) - len(cells))
            preview.rows.append(cells[: len(preview.header)])
        if truncated_bytes:
            preview.more_rows = True
        return preview
    except csv.Error:
        return None
