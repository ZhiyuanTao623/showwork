"""Model-weights policy: the single source of truth for weights validation.

Every discovery must make an explicit choice about model weights. The rules
below are author-supplied declarations; completing them never earns a
"verified" badge.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Protocol

from django.db import models


class WeightsPolicy(models.TextChoices):
    NEW = "new", "New or fine-tuned model"
    EXISTING = "existing", "Existing public model"
    RESTRICTED = "restricted", "Closed or restricted model"
    NONE = "none", "No model involved"


WEIGHT_DETAIL_FIELDS = (
    "weights_model_id",
    "weights_revision",
    "weights_url",
    "weights_is_adapter",
    "weights_base_model",
    "weights_access",
    "weights_restriction",
    "weights_none_reason",
)

RELEVANT_FIELDS = {
    "new": {"weights_is_adapter", "weights_base_model"},
    "existing": {"weights_model_id", "weights_revision", "weights_url"},
    "restricted": {"weights_model_id", "weights_revision", "weights_access", "weights_restriction"},
    "none": {"weights_none_reason"},
}


def prune_irrelevant(content) -> None:
    """Blank weights fields that do not apply to the chosen policy.

    Drafts keep everything (authors may switch back and forth); published
    versions only carry what the chosen policy displays.
    """
    keep = RELEVANT_FIELDS.get(content.weights_policy, set())
    for name in WEIGHT_DETAIL_FIELDS:
        if name not in keep:
            setattr(content, name, False if name == "weights_is_adapter" else "")
    if content.weights_policy == "new" and not content.weights_is_adapter:
        content.weights_base_model = ""


class WeightsMaterial(Protocol):
    """The parts of a weights Material the policy needs."""

    id: object
    url: str
    revision: str

    @property
    def is_upload(self) -> bool: ...

    @property
    def is_blank(self) -> bool: ...


def validate_weights(fields: Mapping[str, object], materials: Iterable[WeightsMaterial] = ()) -> dict[str, str]:
    """Validate a weights declaration.

    ``fields`` holds the ``weights_*`` values of a draft. ``materials`` are its
    weights materials (checkpoint uploads or links). Returns a mapping of
    field name to error message; an empty mapping means the declaration is
    complete. Material-specific keys look like ``material:<id>:revision``.

    Uploaded files are checked for completeness separately (a pending or
    failed upload is never usable); this function only decides what the
    chosen policy requires.
    """
    from research.validators import https_url_error

    def text(name: str) -> str:
        value = fields.get(name) or ""
        return str(value).strip()

    errors: dict[str, str] = {}
    policy = text("weights_policy")

    if policy == WeightsPolicy.NEW:
        usable = [m for m in materials if not m.is_blank and (m.is_upload or m.url.strip())]
        if not usable:
            errors["weights_materials"] = (
                "Upload the checkpoint or add an HTTPS link to the weights (a model registry is best for large files)."
            )
        for material in usable:
            if not material.is_upload and not material.revision.strip():
                errors[f"material:{material.id}:revision"] = (
                    "Add the revision (commit, tag or version) these weights correspond to."
                )
        if fields.get("weights_is_adapter") and not text("weights_base_model"):
            errors["weights_base_model"] = "Name the base model this adapter applies to."

    elif policy == WeightsPolicy.EXISTING:
        if not text("weights_model_id"):
            errors["weights_model_id"] = "Give the model identifier, e.g. org/model-name."
        if not text("weights_revision"):
            errors["weights_revision"] = "Give the exact revision, commit or version you used."
        url = text("weights_url")
        if not url:
            errors["weights_url"] = "Link to the original public weights."
        elif problem := https_url_error(url):
            errors["weights_url"] = problem

    elif policy == WeightsPolicy.RESTRICTED:
        if not text("weights_model_id"):
            errors["weights_model_id"] = "Name the model you used."
        if not text("weights_revision"):
            errors["weights_revision"] = "Give the model version or snapshot date."
        if not text("weights_access"):
            errors["weights_access"] = "Describe how someone could get access (or that they cannot)."
        if not text("weights_restriction"):
            errors["weights_restriction"] = "Explain what cannot be shared and why."

    elif policy == WeightsPolicy.NONE:
        if not text("weights_none_reason"):
            errors["weights_none_reason"] = (
                "Briefly say why no model is involved, e.g. a statistical analysis of existing outputs."
            )

    else:
        errors["weights_policy"] = "Choose how model weights are handled."

    return errors
