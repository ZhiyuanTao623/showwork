"""Publication service: every state change to drafts, files and discoveries.

Views, management commands and tests all go through these functions, so the
rules (ownership, validation, idempotent publishing, conflict detection, file
reference counting) live in exactly one place.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from django.conf import settings
from django.core.files.storage import storages
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Sum
from django.utils import timezone

from research.models import Discovery, Draft, Material, StoredFile, Tag, Version, parse_tags
from research.uploads import human_size
from research.validation import Issue, validate_draft
from research.validators import sanitize_filename, upload_name_error
from research.weights import WeightsPolicy, prune_irrelevant

logger = logging.getLogger(__name__)


class ServiceError(Exception):
    """Base class for expected, user-facing failures."""


class ConflictError(ServiceError):
    """The draft or discovery changed since the client last saw it."""


class UploadError(ServiceError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class PublishFailed(ServiceError):
    issues: list[Issue]

    def __str__(self) -> str:
        return "; ".join(issue.message for issue in self.issues)


def private_storage():
    return storages["private"]


# ---------------------------------------------------------------------------
# Drafts
# ---------------------------------------------------------------------------

TEXT_LIMITS = {
    "insight": 2000,  # validated to 300 at publish; generous so typing is never lost
    "title": 200,
    "summary": 10000,
    "conditions": 5000,
    "verification": 5000,
    "tags_text": 300,
    "limitations": 5000,
    "open_questions": 5000,
    "citations": 5000,
    "weights_model_id": 200,
    "weights_revision": 200,
    "weights_url": 2000,
    "weights_base_model": 200,
    "weights_access": 3000,
    "weights_restriction": 3000,
    "weights_none_reason": 3000,
    "change_note": 300,
}

MATERIAL_TEXT_LIMITS = {
    "label": 200,
    "caption": 2000,
    "url": 2000,
    "revision": 200,
    "license": 100,
    "format": 40,
}


def _clean_text(name: str, value: object) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\x00", "")
    if name == "insight":
        # One finding, one line: newlines become spaces.
        text = " ".join(part.strip() for part in text.split("\n")).strip()
    elif name in {
        "title",
        "weights_model_id",
        "weights_revision",
        "weights_url",
        "weights_base_model",
        "change_note",
        "tags_text",
    }:
        text = " ".join(text.split())
    return text[: TEXT_LIMITS.get(name, 5000)]


def new_draft(owner) -> Draft:
    """Return the owner's empty draft if one exists, otherwise create one.

    Reusing an untouched draft keeps "Publish a discovery" idempotent so
    casual clicks never pile up empty drafts.
    """
    for draft in Draft.objects.filter(owner=owner, state=Draft.State.EDITING, discovery__isnull=True).prefetch_related(
        "materials"
    )[:20]:
        if draft.is_empty():
            return draft
    with transaction.atomic():
        draft = Draft.objects.create(owner=owner)
        Material.objects.create(draft=draft, role=Material.Role.DATA, position=0)
        Material.objects.create(draft=draft, role=Material.Role.CODE, position=0)
    return draft


def save_draft(
    draft: Draft,
    data: Mapping[str, object],
    expected_revision: int | None,
) -> Draft:
    """Apply submitted text fields and material metadata to an editing draft.

    ``expected_revision`` is the revision the client loaded. If the draft has
    moved on (another device saved), raise ConflictError and change nothing.
    Only keys present in ``data`` are updated.
    """
    updates: dict[str, object] = {}
    for name in Draft.CONTENT_FIELDS + ("change_note",):
        if name == "weights_is_adapter":
            if "weights_policy" in data or name in data:
                updates[name] = str(data.get(name, "")).lower() in {"1", "true", "on", "yes"}
            continue
        if name in data:
            updates[name] = _clean_text(name, data.get(name))
    if "weights_policy" in updates and updates["weights_policy"] not in WeightsPolicy.values:
        updates["weights_policy"] = ""
    if "tags_text" in updates:
        updates["tags_text"] = ", ".join(parse_tags(str(updates["tags_text"])))

    with transaction.atomic():
        rows = Draft.objects.filter(
            pk=draft.pk,
            state=Draft.State.EDITING,
            **({"revision": expected_revision} if expected_revision is not None else {}),
        )
        new_revision = (expected_revision if expected_revision is not None else draft.revision) + 1
        changed = rows.update(**updates, revision=new_revision, updated_at=timezone.now())
        if not changed:
            current = Draft.objects.filter(pk=draft.pk).first()
            if current is None or current.state != Draft.State.EDITING:
                raise ConflictError("This draft has already been published or discarded.")
            raise ConflictError("This draft was changed in another window or device. Reload to get the latest version.")
        _save_material_fields(draft, data)
    draft.refresh_from_db()
    return draft


def _save_material_fields(draft: Draft, data: Mapping[str, object]) -> None:
    detach: list[StoredFile] = []
    for material in draft.materials.select_related("stored_file"):
        prefix = f"m-{material.id}-"
        if not any(key.startswith(prefix) for key in data):
            continue
        changed: list[str] = []
        for field, limit in MATERIAL_TEXT_LIMITS.items():
            key = prefix + field
            if key in data:
                value = str(data.get(key) or "").replace("\x00", "").strip()
                if field != "caption":
                    value = " ".join(value.split())
                setattr(material, field, value[:limit])
                changed.append(field)
        if prefix + "kind" in data:
            kind = str(data.get(prefix + "kind") or "")
            material.kind = kind if (kind in Material.Kind.values and material.role == Material.Role.EXTRA) else ""
            changed.append("kind")
        if prefix + "source" in data:
            source = str(data.get(prefix + "source") or "")
            if source in Material.Source.values:
                material.source = source
                changed.append("source")
        # Keep the file XOR link invariant: the chosen source wins.
        if material.source == Material.Source.LINK and material.stored_file_id:
            detach.append(material.stored_file)
            material.stored_file = None
            changed.append("stored_file")
        if material.source == Material.Source.FILE and material.url:
            material.url = ""
            changed.append("url")
        if changed:
            material.save(update_fields=sorted(set(changed)))
    if detach:
        transaction.on_commit(lambda: cleanup_files([sf.pk for sf in detach]))


def _bump(draft: Draft, expected_revision: int | None) -> None:
    qs = Draft.objects.filter(pk=draft.pk, state=Draft.State.EDITING)
    if expected_revision is not None:
        qs = qs.filter(revision=expected_revision)
    new_revision = (expected_revision if expected_revision is not None else draft.revision) + 1
    if not qs.update(revision=new_revision, updated_at=timezone.now()):
        raise ConflictError("This draft was changed in another window or device. Reload to get the latest version.")
    draft.revision = new_revision


def add_material(
    draft: Draft, role: str, expected_revision: int | None = None, source: str = Material.Source.FILE
) -> Material:
    if role not in Material.Role.values:
        raise ServiceError("Unknown material type.")
    if source not in Material.Source.values:
        source = Material.Source.FILE
    with transaction.atomic():
        if draft.materials.count() >= settings.PROOF_MAX_MATERIALS_PER_DRAFT:
            raise ServiceError(
                f"A draft can hold at most {settings.PROOF_MAX_MATERIALS_PER_DRAFT} items. "
                "Bundle related files into an archive or link to a repository."
            )
        _bump(draft, expected_revision)
        last = draft.materials.filter(role=role).aggregate(m=Max("position"))["m"]
        return Material.objects.create(
            draft=draft,
            role=role,
            source=source,
            kind=Material.Kind.OTHER if role == Material.Role.EXTRA else "",
            position=0 if last is None else last + 1,
        )


def remove_material(draft: Draft, material: Material, expected_revision: int | None = None) -> None:
    if material.draft_id != draft.pk:
        raise ServiceError("That item does not belong to this draft.")
    file_id = material.stored_file_id
    with transaction.atomic():
        _bump(draft, expected_revision)
        material.delete()
        _renumber(draft, material.role)
    if file_id:
        cleanup_files([file_id])


def move_material(draft: Draft, material: Material, direction: int, expected_revision: int | None = None) -> None:
    if material.draft_id != draft.pk:
        raise ServiceError("That item does not belong to this draft.")
    with transaction.atomic():
        _bump(draft, expected_revision)
        siblings = list(draft.materials.filter(role=material.role).order_by("position", "id"))
        index = next(i for i, m in enumerate(siblings) if m.pk == material.pk)
        target = index + (1 if direction > 0 else -1)
        if 0 <= target < len(siblings):
            siblings[index], siblings[target] = siblings[target], siblings[index]
        for position, sibling in enumerate(siblings):
            if sibling.position != position:
                Material.objects.filter(pk=sibling.pk).update(position=position)


def _renumber(draft: Draft, role: str) -> None:
    for position, sibling in enumerate(draft.materials.filter(role=role).order_by("position", "id")):
        if sibling.position != position:
            Material.objects.filter(pk=sibling.pk).update(position=position)


def discard_draft(draft: Draft) -> None:
    if draft.state != Draft.State.EDITING:
        raise ServiceError("Only unpublished drafts can be discarded.")
    file_ids = [fid for fid in draft.materials.values_list("stored_file_id", flat=True) if fid]
    draft.delete()
    cleanup_files(file_ids)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def quota_used(owner) -> int:
    return (
        StoredFile.objects.filter(owner=owner)
        .exclude(status=StoredFile.Status.FAILED)
        .aggregate(total=Sum("size"))["total"]
        or 0
    )


def store_upload(owner, uploaded) -> StoredFile:
    """Validate and persist an uploaded file, returning a READY StoredFile.

    The bytes are written under a random key outside any public directory.
    A failure leaves a FAILED record (for diagnostics) and no stray bytes.
    """
    name = sanitize_filename(getattr(uploaded, "name", ""))
    if problem := upload_name_error(name):
        raise UploadError(problem)
    size = getattr(uploaded, "size", None) or 0
    limit = settings.PROOF_MAX_UPLOAD_BYTES
    if size > limit:
        raise UploadError(
            f"“{name}” is {human_size(size)}; the upload limit is {human_size(limit)}. "
            "Use an HTTPS link (e.g. a data repository or model registry) for large files.",
            status=413,
        )
    if size == 0:
        raise UploadError(f"“{name}” is empty.")
    quota = settings.PROOF_ACCOUNT_QUOTA_BYTES
    if quota_used(owner) + size > quota:
        raise UploadError(
            f"This upload would exceed your storage quota of {human_size(quota)}. "
            "Link to large files instead, or remove unused drafts.",
            status=413,
        )

    record = StoredFile.objects.create(owner=owner, original_name=name, size=size)
    storage = private_storage()
    try:
        digest = hashlib.sha256()
        written = 0
        for chunk in uploaded.chunks():
            digest.update(chunk)
            written += len(chunk)
        if written > limit:
            raise UploadError(f"“{name}” exceeds the upload limit of {human_size(limit)}.", status=413)
        uploaded.seek(0)
        saved_key = storage.save(record.key, uploaded)
        record.key = saved_key
        record.size = written
        record.sha256 = digest.hexdigest()
        record.status = StoredFile.Status.READY
        record.save(update_fields=["key", "size", "sha256", "status"])
    except UploadError as exc:
        _fail(record, str(exc))
        raise
    except Exception as exc:
        logger.exception("Storing upload %s failed", record.pk)
        _fail(record, "Storage error")
        raise UploadError("The file could not be stored. Please try again.", status=500) from exc
    return record


def _fail(record: StoredFile, message: str) -> None:
    record.status = StoredFile.Status.FAILED
    record.error = message[:255]
    record.save(update_fields=["status", "error"])
    try:
        private_storage().delete(record.key)
    except Exception:  # pragma: no cover - best effort
        logger.warning("Could not remove partial upload %s", record.key)


def attach_upload(draft: Draft, material: Material, uploaded) -> StoredFile:
    """Store ``uploaded`` and make it the file of ``material`` (a draft item).

    Replacing a file never mutates the old bytes: a published version that
    references the previous StoredFile keeps serving it.
    """
    if material.draft_id != draft.pk or draft.state != Draft.State.EDITING:
        raise UploadError("That item does not belong to an editable draft.", status=404)
    stored = store_upload(draft.owner, uploaded)
    previous = Material.objects.filter(pk=material.pk).values_list("stored_file_id", flat=True).first()
    with transaction.atomic():
        updated = Material.objects.filter(pk=material.pk, draft=draft, draft__state=Draft.State.EDITING).update(
            stored_file=stored, url="", source=Material.Source.FILE
        )
        if updated:
            Material.objects.filter(pk=material.pk, label="").update(label=stored.original_name[:200])
            Draft.objects.filter(pk=draft.pk).update(updated_at=timezone.now())
    if not updated:
        cleanup_files([stored.pk])
        raise UploadError("That item was removed in another window. Reload the draft.", status=409)
    if previous and previous != stored.pk:
        cleanup_files([previous])
    material.refresh_from_db()
    return stored


def cleanup_files(file_ids: Iterable) -> int:
    """Delete stored files that no draft or version references any more."""
    ids = [fid for fid in file_ids if fid]
    if not ids:
        return 0
    removed = 0
    orphans = StoredFile.objects.filter(pk__in=ids).annotate(refs=Count("materials")).filter(refs=0)
    for record in orphans:
        try:
            private_storage().delete(record.key)
        except Exception:  # pragma: no cover
            logger.warning("Could not delete stored file %s", record.key)
            continue
        record.delete()
        removed += 1
    return removed


# ---------------------------------------------------------------------------
# Publishing and revisions
# ---------------------------------------------------------------------------


def publish_draft(
    draft: Draft,
    *,
    expected_revision: int,
    confirmed: bool,
    change_note: str | None = None,
) -> Version:
    """Publish a draft as a new immutable version, exactly once.

    * Duplicate requests (double clicks, retries) return the version the first
      request created instead of making another.
    * A draft that changed after the author reviewed it is rejected.
    * A revision whose base is no longer the current version is rejected.
    * Everything happens in one transaction; on failure the draft is untouched.
    """
    if not confirmed:
        raise PublishFailed(
            [
                Issue(
                    "confirm",
                    "Confirm that you can share this content and have removed secrets and sensitive data.",
                    "field-confirm",
                    "Publish",
                )
            ]
        )

    claim: dict[str, object] = {"state": Draft.State.PUBLISHED, "updated_at": timezone.now()}
    if change_note is not None:
        claim["change_note"] = _clean_text("change_note", change_note)

    with transaction.atomic():
        # Compare-and-set: only one request can move this draft out of EDITING.
        claimed = Draft.objects.filter(pk=draft.pk, state=Draft.State.EDITING, revision=expected_revision).update(
            **claim
        )
        if not claimed:
            current = Draft.objects.select_related("published_version").filter(pk=draft.pk).first()
            if current and current.state == Draft.State.PUBLISHED and current.published_version_id:
                return current.published_version  # idempotent repeat
            raise ConflictError(
                "This draft changed after you reviewed it. Review the latest version before publishing."
            )

        draft = Draft.objects.select_related("discovery", "source_version").get(pk=draft.pk)
        materials = list(draft.materials.select_related("stored_file").order_by("role", "position", "id"))
        issues = validate_draft(draft, materials)
        if issues:
            raise PublishFailed(issues)  # rolls back the claim

        now = timezone.now()
        if draft.discovery_id:
            discovery = Discovery.objects.select_for_update().get(pk=draft.discovery_id)
            if discovery.owner_id != draft.owner_id:
                raise ConflictError("Only the author can publish a revision.")
            if discovery.is_withdrawn:
                raise ConflictError("This discovery was withdrawn and cannot receive new versions.")
            if discovery.is_hidden:
                raise ConflictError("This discovery is hidden by moderators; new versions are paused.")
            if discovery.current_version_id != draft.source_version_id:
                latest = discovery.current_version
                raise ConflictError(
                    f"Version {latest.number} was published after you started this revision. "
                    "Discard this draft and create a new revision from the latest version."
                )
            number = discovery.current_version.number + 1
        else:
            discovery = Discovery.objects.create(owner_id=draft.owner_id, created_at=now)
            number = 1

        version = Version(discovery=discovery, number=number, published_at=now)
        draft.copy_content_to(version)
        version.insight = version.insight.strip()
        version.change_note = draft.change_note.strip()
        prune_irrelevant(version)
        try:
            with transaction.atomic():
                version.save()
        except IntegrityError as exc:
            raise ConflictError("Another version was published at the same moment. Reload and try again.") from exc

        tags = [Tag.objects.get_or_create(slug=slug)[0] for slug in version.tag_list]
        version.tags.set(tags)

        position = {role: 0 for role in Material.Role.values}
        for material in materials:
            if material.is_blank:
                continue
            if material.role == Material.Role.WEIGHTS and version.weights_policy != WeightsPolicy.NEW:
                continue  # checkpoints only accompany a new or fine-tuned model
            Material.objects.create(
                version=version,
                role=material.role,
                kind=material.kind if material.role == Material.Role.EXTRA else "",
                source=material.source,
                label=(material.label.strip() or material.display_label)[:200],
                caption=material.caption.strip(),
                position=position[material.role],
                stored_file=material.stored_file if material.source == Material.Source.FILE else None,
                url=material.url.strip() if material.source == Material.Source.LINK else "",
                revision=material.revision.strip(),
                license=material.license.strip(),
                format=material.format.strip(),
            )
            position[material.role] += 1

        updated = Discovery.objects.filter(
            pk=discovery.pk, current_version_id=draft.source_version_id if draft.discovery_id else None
        ).update(current_version=version)
        if not updated:
            raise ConflictError("Another version was published at the same moment. Reload and try again.")
        discovery.current_version = version  # keep the returned object in sync with the row

        Draft.objects.filter(pk=draft.pk).update(published_version=version)
        # The version owns copies of the material rows now.
        draft.materials.all().delete()

    return version


def create_revision(discovery: Discovery, user) -> Draft:
    """Open (or reuse) a private draft that starts from the current version."""
    if discovery.owner_id != user.pk:
        raise ServiceError("Only the author can revise this discovery.")
    if discovery.is_withdrawn:
        raise ServiceError("Withdrawn discoveries cannot be revised.")
    existing = (
        Draft.objects.filter(owner=user, discovery=discovery, state=Draft.State.EDITING).order_by("-updated_at").first()
    )
    if existing:
        return existing
    source = discovery.current_version
    with transaction.atomic():
        draft = Draft(owner=user, discovery=discovery, source_version=source)
        source.copy_content_to(draft)
        draft.save()
        for material in source.materials.all():
            Material.objects.create(
                draft=draft,
                role=material.role,
                kind=material.kind,
                source=material.source,
                label=material.label,
                caption=material.caption,
                position=material.position,
                stored_file_id=material.stored_file_id,  # immutable bytes are shared
                url=material.url,
                revision=material.revision,
                license=material.license,
                format=material.format,
            )
    return draft


def withdraw_discovery(discovery: Discovery, user, reason: str) -> Discovery:
    from moderation.models import ModerationEvent

    reason = " ".join((reason or "").split())[:1000]
    if discovery.owner_id != user.pk:
        raise ServiceError("Only the author can withdraw this discovery.")
    if not reason:
        raise ServiceError("Give a short reason for withdrawing.")
    if discovery.is_withdrawn:
        return discovery
    with transaction.atomic():
        Discovery.objects.filter(pk=discovery.pk).update(
            status=Discovery.Status.WITHDRAWN, withdrawn_at=timezone.now(), withdrawal_reason=reason
        )
        ModerationEvent.objects.create(
            actor=user,
            action=ModerationEvent.Action.WITHDRAW,
            discovery=discovery,
            reason=reason,
        )
        # Pending revision drafts can no longer be published.
        for draft in Draft.objects.filter(discovery=discovery, state=Draft.State.EDITING):
            discard_draft(draft)
    discovery.refresh_from_db()
    return discovery
