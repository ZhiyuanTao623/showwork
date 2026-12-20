"""View-model shared by the public discovery page and the composer preview.

Both render ``research/_discovery_body.html`` with a ``DiscoveryDoc`` so the
author previews exactly the component readers will see.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from research import viewers
from research.models import Material, ResearchContent
from research.previews import csv_preview
from research.services import private_storage
from research.validators import https_url_error


@dataclass
class DiscoveryDoc:
    content: ResearchContent
    author: object
    number: int
    date: datetime | None
    is_preview: bool = False
    data: list[Material] = field(default_factory=list)
    code: list[Material] = field(default_factory=list)
    weights: list[Material] = field(default_factory=list)
    extras: list[Material] = field(default_factory=list)

    @property
    def evidence_count(self) -> int:
        return len(self.data) + len(self.code) + len(self.weights)


def build_doc(
    content: ResearchContent,
    *,
    author,
    materials: Iterable[Material],
    href_for: Callable[[Material], str | None],
    number: int,
    date: datetime | None,
    is_preview: bool = False,
    request=None,
    with_previews: bool = True,
) -> DiscoveryDoc:
    doc = DiscoveryDoc(content=content, author=author, number=number, date=date, is_preview=is_preview)
    storage = private_storage()
    buckets = {
        Material.Role.DATA: doc.data,
        Material.Role.CODE: doc.code,
        Material.Role.WEIGHTS: doc.weights,
        Material.Role.EXTRA: doc.extras,
    }
    for material in sorted(materials, key=lambda m: (m.position, str(m.id))):
        if material.is_blank:
            continue
        upload_ready = material.is_upload and material.stored_file.is_ready
        material.ready = upload_ready or (material.is_external and https_url_error(material.url) is None)
        material.href = href_for(material) if material.ready else None
        material.table = None
        material.viewer_html = ""
        if with_previews and upload_ready and material.is_csv:
            material.table = csv_preview(material.stored_file, storage)
        if with_previews and upload_ready and not is_preview:
            material.viewer_html = viewers.render_for(material, storage, request)
        buckets[material.role].append(material)
    if content.weights_policy != "new":
        doc.weights = []  # irrelevant download controls stay hidden
    return doc
