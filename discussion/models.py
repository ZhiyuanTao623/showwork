"""Discussion attached to a specific published version, plus notifications."""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Visibility(models.TextChoices):
    VISIBLE = "visible", "Visible"
    HIDDEN = "hidden", "Hidden by moderators"


class Thread(models.Model):
    class Kind(models.TextChoices):
        QUESTION = "question", "Question"
        COMMENT = "comment", "Comment"
        CHALLENGE = "challenge", "Challenge"
        REPLICATION = "replication", "Replication report"

    version = models.ForeignKey("research.Version", on_delete=models.CASCADE, related_name="threads")
    # Optional: the specific artifact the thread is about. Must belong to ``version``.
    material = models.ForeignKey(
        "research.Material", null=True, blank=True, on_delete=models.SET_NULL, related_name="threads"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="threads")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.QUESTION)
    body = models.TextField(max_length=5000)
    evidence_url = models.CharField(max_length=2000, blank=True)
    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.VISIBLE)
    created_at = models.DateTimeField(default=timezone.now)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["version", "created_at"], name="thread_version_idx")]

    def clean(self):
        if self.material_id and self.material.version_id != self.version_id:
            raise ValidationError("The artifact does not belong to this version.")

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_hidden(self) -> bool:
        return self.visibility == Visibility.HIDDEN

    @property
    def is_readable(self) -> bool:
        return not self.is_deleted and not self.is_hidden

    @property
    def anchor(self) -> str:
        return f"thread-{self.pk}"

    @property
    def is_self_reported(self) -> bool:
        return self.kind == self.Kind.REPLICATION

    def get_absolute_url(self) -> str:
        return f"{self.version.get_absolute_url()}#{self.anchor}"

    def __str__(self) -> str:
        return f"{self.get_kind_display()} #{self.pk}"


class Reply(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="replies")
    # The reply this one answers, if any. Must belong to the same thread.
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="replies")
    body = models.TextField(max_length=5000)
    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.VISIBLE)
    created_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "replies"
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["thread", "created_at"], name="reply_thread_idx")]

    def clean(self):
        if self.parent_id and self.parent.thread_id != self.thread_id:
            raise ValidationError("The parent reply belongs to a different thread.")

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_hidden(self) -> bool:
        return self.visibility == Visibility.HIDDEN

    @property
    def is_readable(self) -> bool:
        return not self.is_deleted and not self.is_hidden

    @property
    def anchor(self) -> str:
        return f"reply-{self.pk}"

    def get_absolute_url(self) -> str:
        return f"{self.thread.version.get_absolute_url()}#{self.anchor}"

    def __str__(self) -> str:
        return f"Reply #{self.pk}"


class Notification(models.Model):
    class Event(models.TextChoices):
        NEW_THREAD = "new_thread", "New thread on your discovery"
        REPLY = "reply", "Reply"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    event = models.CharField(max_length=12, choices=Event.choices)
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="notifications")
    reply = models.ForeignKey(Reply, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["recipient", "read_at", "-created_at"], name="notification_inbox_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "thread"],
                condition=Q(reply__isnull=True),
                name="notification_unique_thread_event",
            ),
            models.UniqueConstraint(
                fields=["recipient", "reply"],
                condition=Q(reply__isnull=False),
                name="notification_unique_reply_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_event_display()} for @{self.recipient.username}"

    @property
    def target(self):
        return self.reply or self.thread

    @property
    def target_url(self) -> str:
        return self.target.get_absolute_url()

    def snippet(self) -> str | None:
        """Text preview, or None when the content is no longer public."""
        discovery = self.thread.version.discovery
        if not discovery.is_public:
            return None
        target = self.target
        if not target.is_readable or self.thread.is_hidden:
            return None
        text = " ".join(target.body.split())
        return text if len(text) <= 160 else text[:157] + "…"
