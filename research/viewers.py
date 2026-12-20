"""Registry for optional, schema-specific evidence viewers.

The platform renders every artifact generically and never needs a viewer.
Separately installed apps (such as the opt-in synthetic example) may register
a viewer for a precise file schema. A viewer must be read-only, must not
execute user content, and must leave the generic download in place.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from django.utils.safestring import SafeString


@dataclass(frozen=True)
class Viewer:
    name: str
    matches: Callable[[object, object], bool]  # (material, storage) -> bool
    render: Callable[[object, object, object], SafeString | str]  # (material, storage, request)


logger = logging.getLogger(__name__)

_registry: list[Viewer] = []


def register(viewer: Viewer) -> None:
    if all(v.name != viewer.name for v in _registry):
        _registry.append(viewer)


def unregister(name: str) -> None:
    _registry[:] = [v for v in _registry if v.name != name]


def render_for(material, storage, request) -> str:
    for viewer in _registry:
        try:
            if viewer.matches(material, storage):
                return viewer.render(material, storage, request)
        except Exception:  # a broken optional viewer must never break the page
            logger.warning("Viewer %s failed for material %s", viewer.name, getattr(material, "pk", "?"), exc_info=True)
    return ""
