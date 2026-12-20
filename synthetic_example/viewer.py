"""Opt-in viewer for the exact synthetic-example CSV schema.

Registered only when the ``synthetic_example`` app is installed. It reads the
CSV (bounded), computes Recall@1 two ways and renders a static toggle. Every
other file keeps the generic evidence view.
"""

from __future__ import annotations

import csv
import io

from django.template.loader import render_to_string

from research.viewers import Viewer
from synthetic_example.data import HEADER, recall_summary

MAX_BYTES = 1024 * 1024


def _read(material, storage):
    with storage.open(material.stored_file.key, "rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return None
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))


def matches(material, storage) -> bool:
    if material.role != "data" or not material.is_upload or material.stored_file.extension != "csv":
        return False
    if material.stored_file.size > MAX_BYTES:
        return False
    with storage.open(material.stored_file.key, "rb") as handle:
        first_line = handle.readline(512).decode("utf-8-sig", errors="replace").strip()
    return first_line.split(",") == HEADER


def render(material, storage, request):
    records = _read(material, storage)
    if not records:
        return ""
    try:
        summary = recall_summary(records)
    except (KeyError, ValueError, ZeroDivisionError):
        return ""
    if not summary:
        return ""
    return render_to_string(
        "synthetic_example/viewer.html",
        {"s": summary, "anchor": material.anchor, "groups": sorted(summary["groups"].items())},
        request,
    )


VIEWER = Viewer(name="synthetic-recall-at-1", matches=matches, render=render)
