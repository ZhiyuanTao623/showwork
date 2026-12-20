"""Reports from users and an append-only audit trail of moderation actions."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

TARGET_EXACTLY_ONE = (
    Q(discovery__isnull=False, thread__isnull=True, reply__isnull=True)
    | Q(discovery__isnull=True, thread__isnull=False, reply__isnull=True)
    | Q(discovery__isnull=True, thread__isnull=True, reply__isnull=False)
)


class Report(models.Model):
    class Reason(models.TextChoices):
        SPAM = "spam", "Spam or advertising"
        ABUSE = "abuse", "Harassment or abuse"
        SENSITIVE = "sensitive", "Exposes personal data or secrets"
        RIGHTS = "rights", "Infringes copyright or other rights"
        MISLEADING = "misleading", "Deliberately fabricated or misleading"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="reports_filed"
    )
    discovery = models.ForeignKey(
        "research.Discovery", null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    thread = models.ForeignKey(
        "discussion.Thread", null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    reply = models.ForeignKey(
        "discussion.Reply", null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    reason = models.CharField(max_length=12, choices=Reason.choices)
    details = models.TextField(max_length=2000, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=TARGET_EXACTLY_ONE, name="report_single_target")]
        indexes = [models.Index(fields=["status", "-created_at"], name="report_queue_idx")]

    @property
    def target(self):
        return self.discovery or self.thread or self.reply

    @property
    def target_type(self) -> str:
        if self.discovery_id:
            return "discovery"
        if self.thread_id:
            return "thread"
        return "reply"

    def __str__(self) -> str:
        return f"Report #{self.pk} ({self.get_reason_display()})"


class ModerationEvent(models.Model):
    """Append-only record of every hide, restore, resolve and withdrawal."""

    class Action(models.TextChoices):
        HIDE = "hide", "Hidden"
        RESTORE = "restore", "Restored"
        RESOLVE = "resolve", "Report resolved"
        WITHDRAW = "withdraw", "Withdrawn by author"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    action = models.CharField(max_length=10, choices=Action.choices)
    report = models.ForeignKey(Report, null=True, blank=True, on_delete=models.SET_NULL, related_name="events")
    discovery = models.ForeignKey(
        "research.Discovery", null=True, blank=True, on_delete=models.SET_NULL, related_name="moderation_events"
    )
    thread = models.ForeignKey("discussion.Thread", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reply = models.ForeignKey("discussion.Reply", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reason = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.get_action_display()} by {self.actor} at {self.created_at:%Y-%m-%d %H:%M}"
