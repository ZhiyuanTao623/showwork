"""Publication rules for a draft.

``validate_draft`` is used three ways: to show the composer checklist, to list
problems on the review page, and to re-check on the server inside the publish
transaction. It never blocks on optional material (title, paper, video...).
"""

from __future__ import annotations

from dataclasses import dataclass

from research.models import Draft, Material
from research.validators import https_url_error
from research.weights import validate_weights

INSIGHT_MAX = 300


@dataclass(frozen=True)
class Issue:
    key: str  # form field name or logical key, e.g. "insight", "data", "m-<uuid>-url"
    message: str
    anchor: str  # element id in the composer to jump to
    section: str  # human section name


@dataclass(frozen=True)
class Advice:
    """A non-blocking recommendation shown before publishing."""

    message: str
    anchor: str


def usable(material: Material) -> bool:
    if material.is_blank:
        return False
    if material.source == Material.Source.FILE:
        return material.stored_file_id is not None and material.stored_file.is_ready
    return bool(material.url.strip()) and https_url_error(material.url) is None


def material_issues(material: Material) -> list[Issue]:
    """Problems with one non-blank material."""
    if material.is_blank:
        return []
    mid = material.id
    anchor = f"mat-{mid}"
    section = material.get_role_display()
    issues: list[Issue] = []
    if material.source == Material.Source.FILE:
        sf = material.stored_file if material.stored_file_id else None
        if sf is None:
            issues.append(Issue(f"m-{mid}-file", "Choose a file to upload, or remove this item.", anchor, section))
        elif not sf.is_ready:
            issues.append(
                Issue(f"m-{mid}-file", "This upload did not finish. Retry it or remove the item.", anchor, section)
            )
    else:
        problem = https_url_error(material.url)
        if problem:
            issues.append(Issue(f"m-{mid}-url", problem, anchor, section))
    if material.role == Material.Role.EXTRA and not material.kind:
        issues.append(Issue(f"m-{mid}-kind", "Choose what kind of material this is.", anchor, section))
    return issues


def validate_draft(draft: Draft, materials: list[Material] | None = None) -> list[Issue]:
    if materials is None:
        materials = list(draft.materials.select_related("stored_file"))
    issues: list[Issue] = []

    insight = (draft.insight or "").strip()
    if not insight:
        issues.append(
            Issue("insight", "State your finding in one concise sentence.", "field-insight", "What did you find?")
        )
    elif len(insight) > INSIGHT_MAX:
        issues.append(
            Issue(
                "insight",
                f"Keep the insight to {INSIGHT_MAX} characters (currently {len(insight)}). "
                "Move detail into the conditions or summary.",
                "field-insight",
                "What did you find?",
            )
        )

    by_role: dict[str, list[Material]] = {role: [] for role in Material.Role.values}
    for material in materials:
        by_role[material.role].append(material)
        if material.role == Material.Role.WEIGHTS and draft.weights_policy != "new":
            continue  # not published unless the model is new or fine-tuned
        issues.extend(material_issues(material))

    if not any(usable(m) for m in by_role[Material.Role.DATA]):
        issues.append(
            Issue(
                "data",
                "Add at least one data file or HTTPS link with the raw observations, logs or measurements.",
                "section-data",
                "Show the evidence",
            )
        )
    # Code is optional: a discovery without code is published and labeled "No code shared".

    weight_fields = {name: getattr(draft, name) for name in Draft.CONTENT_FIELDS if name.startswith("weights_")}
    weight_materials = [m for m in by_role[Material.Role.WEIGHTS] if not m.is_blank]
    for key, message in validate_weights(weight_fields, weight_materials).items():
        if key.startswith("material:"):
            _, mid, field = key.split(":", 2)
            issues.append(Issue(f"m-{mid}-{field}", message, f"mat-{mid}", "Model weights"))
        else:
            anchor = "section-weights" if key in {"weights_policy", "weights_materials"} else f"field-{key}"
            issues.append(Issue(key, message, anchor, "Model weights"))

    if not (draft.conditions or "").strip():
        issues.append(
            Issue(
                "conditions",
                "Describe the conditions under which you observed this.",
                "field-conditions",
                "How to check it",
            )
        )
    if not (draft.verification or "").strip():
        issues.append(
            Issue(
                "verification", "Tell readers how they can check the result.", "field-verification", "How to check it"
            )
        )

    if draft.is_revision and not (draft.change_note or "").strip():
        issues.append(Issue("change_note", "Summarize what changed in this version.", "field-change_note", "Publish"))

    return issues


def advice_for(draft: Draft, materials: list[Material]) -> list[Advice]:
    tips: list[Advice] = []
    if not any(usable(m) for m in materials if m.role == Material.Role.CODE):
        tips.append(
            Advice(
                "No code is attached. You can publish without it; the page will say “No code shared”. "
                "Readers check results more easily with a script or repository link.",
                "section-code",
            )
        )
    for material in materials:
        if (
            material.role == Material.Role.CODE
            and material.source == Material.Source.LINK
            and material.url.strip()
            and not material.revision.strip()
        ):
            tips.append(
                Advice(
                    f"“{material.display_label}”: add a commit or release so readers get the exact code you ran.",
                    f"mat-{material.id}",
                )
            )
    return tips
