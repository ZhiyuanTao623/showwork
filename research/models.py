"""Core publication model.

A *Discovery* is the stable public identity of a finding. Each publication of
it is an immutable *Version* (v1, v2, ...). Authors edit private *Drafts*;
publishing a draft snapshots it into a new Version. Files are stored once as
immutable *StoredFile* rows and referenced by *Material* rows that belong to
exactly one draft or one version.
"""

from __future__ import annotations

import secrets
import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from research.validators import file_extension, https_url_error
from research.weights import WeightsPolicy

PUBLIC_ID_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"


def generate_public_id() -> str:
    return "".join(secrets.choice(PUBLIC_ID_ALPHABET) for _ in range(10))


def generate_storage_key() -> str:
    return f"uploads/{secrets.token_hex(1)}/{secrets.token_hex(16)}"


def parse_tags(text: str) -> list[str]:
    """Normalize a comma-separated tag string into slugs (max 8, 32 chars)."""
    tags: list[str] = []
    for raw in (text or "").replace("#", " ").split(","):
        slug = "-".join("".join(ch for ch in part.lower() if ch.isalnum() or ch == "-") for part in raw.split()).strip(
            "-"
        )
        slug = slug[:32].strip("-")
        if slug and slug not in tags:
            tags.append(slug)
    return tags[:8]


class Tag(models.Model):
    slug = models.SlugField(max_length=40, unique=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self) -> str:
        return self.slug


class StoredFile(models.Model):
    """Immutable uploaded bytes. Never modified after it becomes READY."""

    class Status(models.TextChoices):
        PENDING = "pending", "Uploading"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.CharField(max_length=100, unique=True, default=generate_storage_key)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stored_files")
    original_name = models.CharField(max_length=255)
    size = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["owner", "status"])]

    @property
    def extension(self) -> str:
        return file_extension(self.original_name)

    @property
    def is_ready(self) -> bool:
        return self.status == self.Status.READY

    def __str__(self) -> str:
        return f"{self.original_name} ({self.status})"


class ResearchContent(models.Model):
    """Editable fields shared by drafts and the versions published from them."""

    insight = models.TextField(blank=True)
    title = models.CharField(max_length=200, blank=True)
    summary = models.TextField(blank=True)
    conditions = models.TextField(blank=True)
    verification = models.TextField(blank=True)
    tags_text = models.CharField(max_length=300, blank=True)
    limitations = models.TextField(blank=True)
    open_questions = models.TextField(blank=True)
    citations = models.TextField(blank=True)

    weights_policy = models.CharField(max_length=12, choices=WeightsPolicy.choices, blank=True)
    weights_model_id = models.CharField(max_length=200, blank=True)
    weights_revision = models.CharField(max_length=200, blank=True)
    weights_url = models.CharField(max_length=2000, blank=True)
    weights_is_adapter = models.BooleanField(default=False)
    weights_base_model = models.CharField(max_length=200, blank=True)
    weights_access = models.TextField(blank=True)
    weights_restriction = models.TextField(blank=True)
    weights_none_reason = models.TextField(blank=True)

    CONTENT_FIELDS = (
        "insight",
        "title",
        "summary",
        "conditions",
        "verification",
        "tags_text",
        "limitations",
        "open_questions",
        "citations",
        "weights_policy",
        "weights_model_id",
        "weights_revision",
        "weights_url",
        "weights_is_adapter",
        "weights_base_model",
        "weights_access",
        "weights_restriction",
        "weights_none_reason",
    )

    class Meta:
        abstract = True

    @property
    def tag_list(self) -> list[str]:
        return parse_tags(self.tags_text)

    @property
    def weights_restricted(self) -> bool:
        return self.weights_policy == WeightsPolicy.RESTRICTED

    @property
    def citation_lines(self) -> list[str]:
        return [line.strip() for line in self.citations.splitlines() if line.strip()]

    @property
    def weights_url_is_valid(self) -> bool:
        return bool(self.weights_url) and https_url_error(self.weights_url) is None

    def copy_content_to(self, other: ResearchContent) -> None:
        for field in self.CONTENT_FIELDS:
            setattr(other, field, getattr(self, field))


class DiscoveryQuerySet(models.QuerySet):
    def public(self):
        return self.filter(
            status=Discovery.Status.PUBLISHED,
            is_hidden=False,
            current_version__isnull=False,
        )


class Discovery(models.Model):
    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        WITHDRAWN = "withdrawn", "Withdrawn"

    public_id = models.CharField(max_length=16, unique=True, default=generate_public_id, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="discoveries")
    created_at = models.DateTimeField(default=timezone.now)
    current_version = models.ForeignKey("Version", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PUBLISHED)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.TextField(blank=True)
    is_hidden = models.BooleanField(default=False)
    hidden_reason = models.TextField(blank=True)
    hidden_at = models.DateTimeField(null=True, blank=True)

    objects = DiscoveryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "discoveries"
        indexes = [
            models.Index(fields=["status", "is_hidden", "-created_at"], name="discovery_feed_idx"),
            models.Index(fields=["owner", "-created_at"], name="discovery_owner_idx"),
        ]

    def __str__(self) -> str:
        return self.public_id

    def get_absolute_url(self) -> str:
        return reverse("research:discovery", args=[self.public_id])

    @property
    def is_public(self) -> bool:
        return self.status == self.Status.PUBLISHED and not self.is_hidden

    @property
    def is_withdrawn(self) -> bool:
        return self.status == self.Status.WITHDRAWN

    def can_view_content(self, user) -> bool:
        """Whether ``user`` may read versions and download platform-hosted files."""
        if self.is_withdrawn:
            return bool(user and user.is_authenticated and user.is_staff)
        if self.is_hidden:
            return bool(user and user.is_authenticated and (user.is_staff or user.pk == self.owner_id))
        return True


class Version(ResearchContent):
    discovery = models.ForeignKey(Discovery, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    change_note = models.CharField(max_length=300, blank=True)
    published_at = models.DateTimeField(default=timezone.now)
    tags = models.ManyToManyField(Tag, blank=True, related_name="versions")

    class Meta:
        ordering = ["discovery_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["discovery", "number"], name="version_number_unique_per_discovery"),
            models.CheckConstraint(condition=Q(number__gte=1), name="version_number_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.discovery.public_id} v{self.number}"

    def get_absolute_url(self) -> str:
        return reverse("research:version", args=[self.discovery.public_id, self.number])


class Draft(ResearchContent):
    class State(models.TextChoices):
        EDITING = "editing", "Editing"
        PUBLISHED = "published", "Published"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="drafts")
    # Set when the draft is a revision of an existing discovery.
    discovery = models.ForeignKey(
        Discovery, null=True, blank=True, on_delete=models.CASCADE, related_name="revision_drafts"
    )
    source_version = models.ForeignKey(Version, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    change_note = models.CharField(max_length=300, blank=True)
    # Incremented on every save. Clients send the value they started from so
    # a stale tab or device cannot silently overwrite newer work.
    revision = models.PositiveIntegerField(default=0)
    state = models.CharField(max_length=10, choices=State.choices, default=State.EDITING)
    published_version = models.ForeignKey(Version, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["owner", "state", "-updated_at"], name="draft_owner_idx")]

    def __str__(self) -> str:
        return f"Draft {self.pk}"

    def get_absolute_url(self) -> str:
        return reverse("research:draft", args=[self.pk])

    @property
    def is_revision(self) -> bool:
        return self.discovery_id is not None

    @property
    def is_editing(self) -> bool:
        return self.state == self.State.EDITING

    def is_empty(self) -> bool:
        if any(
            (getattr(self, f) or "").strip() if isinstance(getattr(self, f), str) else getattr(self, f)
            for f in self.CONTENT_FIELDS
        ):
            return False
        return not any(not m.is_blank for m in self.materials.all())


class Material(models.Model):
    """One piece of evidence or supporting material: a stored file XOR a link."""

    class Role(models.TextChoices):
        DATA = "data", "Experimental data"
        CODE = "code", "Code"
        WEIGHTS = "weights", "Model weights"
        EXTRA = "extra", "Additional material"

    class Kind(models.TextChoices):
        PAPER = "paper", "Paper"
        SLIDES = "slides", "Slides"
        VIDEO = "video", "Video"
        NOTEBOOK = "notebook", "Notebook"
        FIGURE = "figure", "Figure"
        AUDIO = "audio", "Audio"
        BLOG = "blog", "Blog post"
        DEMO = "demo", "Interactive demo"
        OTHER = "other", "Other"

    class Source(models.TextChoices):
        FILE = "file", "Upload a file"
        LINK = "link", "HTTPS link"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    draft = models.ForeignKey(Draft, null=True, blank=True, on_delete=models.CASCADE, related_name="materials")
    version = models.ForeignKey(Version, null=True, blank=True, on_delete=models.CASCADE, related_name="materials")
    role = models.CharField(max_length=10, choices=Role.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices, blank=True)
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.FILE)
    label = models.CharField(max_length=200, blank=True)
    caption = models.TextField(blank=True)
    position = models.PositiveIntegerField(default=0)
    stored_file = models.ForeignKey(
        StoredFile, null=True, blank=True, on_delete=models.PROTECT, related_name="materials"
    )
    url = models.CharField(max_length=2000, blank=True)
    revision = models.CharField(max_length=200, blank=True)
    license = models.CharField(max_length=100, blank=True)
    format = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(draft__isnull=False, version__isnull=True) | Q(draft__isnull=True, version__isnull=False)),
                name="material_belongs_to_draft_xor_version",
            ),
            models.CheckConstraint(
                condition=Q(stored_file__isnull=True) | Q(url=""),
                name="material_file_xor_url",
            ),
        ]
        indexes = [
            models.Index(fields=["version", "role", "position"], name="material_version_idx"),
            models.Index(fields=["draft", "role", "position"], name="material_draft_idx"),
        ]

    def __str__(self) -> str:
        return self.display_label

    # -- display helpers ---------------------------------------------------

    @property
    def anchor(self) -> str:
        return f"artifact-{self.id.hex[:10]}"

    @property
    def is_upload(self) -> bool:
        return self.stored_file_id is not None

    @property
    def is_external(self) -> bool:
        return not self.is_upload and bool(self.url)

    @property
    def is_blank(self) -> bool:
        return not (
            self.stored_file_id
            or self.url.strip()
            or self.label.strip()
            or self.caption.strip()
            or self.revision.strip()
        )

    @property
    def url_error(self) -> str | None:
        return https_url_error(self.url) if self.url else None

    @property
    def host(self) -> str:
        try:
            return urlsplit(self.url).hostname or ""
        except ValueError:
            return ""

    @property
    def display_label(self) -> str:
        if self.label.strip():
            return self.label.strip()
        if self.stored_file_id:
            return self.stored_file.original_name
        if self.url:
            path = urlsplit(self.url).path.rstrip("/")
            return path.rsplit("/", 1)[-1] or self.host or self.url
        return self.get_kind_display() if self.kind else self.get_role_display()

    @property
    def format_label(self) -> str:
        if self.format.strip():
            return self.format.strip()
        if self.stored_file_id:
            return self.stored_file.extension.upper()
        return ""

    @property
    def kind_label(self) -> str:
        if self.role == self.Role.EXTRA:
            return self.get_kind_display() if self.kind else "Other"
        return self.get_role_display()

    @property
    def action_label(self) -> str:
        if self.is_upload:
            ext = self.stored_file.extension.upper()
            return f"Download {ext}" if ext else "Download file"
        if self.role == self.Role.CODE:
            return "View repository"
        if self.role == self.Role.WEIGHTS:
            return "Open model"
        if self.role == self.Role.DATA:
            return "Open data source"
        return {
            self.Kind.PAPER: "Read paper",
            self.Kind.SLIDES: "View slides",
            self.Kind.VIDEO: "Watch video",
            self.Kind.NOTEBOOK: "Open notebook",
            self.Kind.FIGURE: "View figure",
            self.Kind.AUDIO: "Listen",
            self.Kind.BLOG: "Read post",
            self.Kind.DEMO: "Open demo",
        }.get(self.kind, "Open link")

    @property
    def is_csv(self) -> bool:
        return self.is_upload and self.stored_file.extension in {"csv", "tsv"}

    @property
    def unsafe_to_load(self) -> bool:
        """Formats that can execute code when loaded by a reader's tools."""
        return self.is_upload and self.stored_file.extension in {"pkl", "joblib", "pt", "pth", "ckpt", "bin"}

    @property
    def revision_label(self) -> str:
        if self.role == self.Role.CODE:
            return "Commit or release"
        if self.role == self.Role.WEIGHTS:
            return "Revision"
        return "Version or date"
