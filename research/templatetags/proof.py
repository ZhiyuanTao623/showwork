"""Template helpers: icons, plain-text rendering, evidence summaries."""

from __future__ import annotations

from django import template
from django.template.defaultfilters import linebreaksbr, urlize
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from research.models import Material
from research.weights import WeightsPolicy

register = template.Library()

# Simple stroke icons on a 24×24 grid (shapes adapted from Lucide, ISC license).
ICONS = {
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>',
    "external": '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "data": '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
    "code": '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
    "model": '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M15 2v2M15 20v2M2 15h2M2 9h2M20 15h2M20 9h2M9 2v2M9 20v2"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "message": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    "copy": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "bell": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "up": '<path d="m18 15-6-6-6 6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "trash": '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    "flag": '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "alert": '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "eye": '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
    "layers": '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>',
    "reply": '<path d="m15 10 5 5-5 5"/><path d="M4 4v7a4 4 0 0 0 4 4h12"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "retry": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    "tag": '<path d="M12 2H2v10l9.29 9.29a1 1 0 0 0 1.41 0l8.59-8.59a1 1 0 0 0 0-1.41Z"/><circle cx="7" cy="7" r="1.5"/>',
    "undo": '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    "mark": '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/>',
    "paper": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>',
}


@register.simple_tag
def icon(name: str, size: int = 16, label: str = ""):
    paths = ICONS.get(name, ICONS["file"])
    accessibility = (
        format_html(' role="img" aria-label="{}"', label)
        if label
        else mark_safe(' aria-hidden="true" focusable="false"')
    )
    return format_html(
        '<svg class="icon" width="{0}" height="{0}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"{1}>{2}</svg>',
        size,
        accessibility,
        mark_safe(paths),  # noqa: S308 - constant SVG markup from ICONS, never user input
    )


@register.filter(is_safe=True, needs_autoescape=True)
def plaintext(value, autoescape=True):
    """Render user text as inert plain text: escaped, links clickable, line breaks kept."""
    return linebreaksbr(urlize(value or "", autoescape=autoescape), autoescape=False)


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key, "")
    except AttributeError:
        return ""


@register.simple_tag
def field_error(errors, key):
    message = errors.get(key) if errors else None
    if not message:
        return ""
    return format_html('<p class="field-error" role="alert">{}{}</p>', icon("alert", 14), message)


@register.simple_tag
def material_error(errors, material, field):
    return field_error(errors, f"m-{material.id}-{field}")


@register.filter
def evidence_chips(version):
    """Short, honest summary of what a reader can access, for feed cards."""
    if version is None:
        return []
    groups: dict[str, list[Material]] = {role: [] for role in Material.Role.values}
    for material in version.materials.all():
        groups[material.role].append(material)

    def describe(items: list[Material]) -> str:
        parts: list[str] = []
        for m in items:
            label = m.format_label or ("link" if m.is_external else "file")
            if m.role == Material.Role.CODE and m.is_external:
                label = "repository"
            if label not in parts:
                parts.append(label)
        return ", ".join(parts[:3])

    chips = []
    if groups["data"]:
        chips.append({"icon": "data", "text": f"Data · {describe(groups['data'])}", "css": ""})
    if groups["code"]:
        chips.append({"icon": "code", "text": f"Code · {describe(groups['code'])}", "css": ""})
    else:
        chips.append({"icon": "code", "text": "No code shared", "css": "chip-muted"})
    policy = version.weights_policy
    if policy == WeightsPolicy.NEW and groups["weights"]:
        chips.append({"icon": "model", "text": f"Weights · {describe(groups['weights'])}", "css": ""})
    elif policy == WeightsPolicy.EXISTING:
        chips.append({"icon": "model", "text": "Public model", "css": ""})
    elif policy == WeightsPolicy.RESTRICTED:
        chips.append({"icon": "lock", "text": "Weights restricted", "css": "chip-warn"})
    elif policy == WeightsPolicy.NONE:
        chips.append({"icon": "model", "text": "No model", "css": "chip-muted"})
    kinds: list[str] = []
    for m in groups["extra"]:
        if m.kind_label not in kinds:
            kinds.append(m.kind_label)
    if kinds:
        chips.append(
            {"icon": "layers", "text": ", ".join(kinds[:3]) + ("…" if len(kinds) > 3 else ""), "css": "chip-muted"}
        )
    return chips


@register.filter
def role_label(role: str) -> str:
    return {
        "data": "Data",
        "code": "Code",
        "weights": "Checkpoint",
        "extra": "Material",
    }.get(role, role)


@register.filter
def short_hash(value: str, length: int = 12) -> str:
    return (value or "")[: int(length)]
