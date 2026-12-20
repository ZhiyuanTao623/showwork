"""Moderation actions. Each one writes an append-only ModerationEvent."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from discussion.models import Reply, Thread, Visibility
from moderation.models import ModerationEvent, Report
from research.models import Discovery


class ModerationError(Exception):
    pass


def resolve_target(target_type: str, target_id: str):
    """Return the object a report or action refers to, or None."""
    if target_type == "discovery":
        return Discovery.objects.select_related("owner", "current_version").filter(public_id=target_id).first()
    try:
        pk = int(target_id)
    except (TypeError, ValueError):
        return None
    if target_type == "thread":
        return Thread.objects.select_related("version__discovery", "author").filter(pk=pk).first()
    if target_type == "reply":
        return Reply.objects.select_related("thread__version__discovery", "author").filter(pk=pk).first()
    return None


def target_kwargs(target) -> dict:
    if isinstance(target, Discovery):
        return {"discovery": target}
    if isinstance(target, Thread):
        return {"thread": target}
    if isinstance(target, Reply):
        return {"reply": target}
    raise ModerationError("Unknown target.")


def file_report(*, reporter, target, reason: str, details: str) -> Report:
    if reason not in Report.Reason.values:
        raise ModerationError("Choose a reason for the report.")
    details = (details or "").strip()[:2000]
    return Report.objects.create(reporter=reporter, reason=reason, details=details, **target_kwargs(target))


def _clean_reason(reason: str) -> str:
    reason = " ".join((reason or "").split())[:1000]
    if not reason:
        raise ModerationError("Record a reason for this action.")
    return reason


def _close_reports(target, actor, note: str, report: Report | None) -> None:
    open_reports = Report.objects.filter(status=Report.Status.OPEN, **target_kwargs(target))
    open_reports.update(
        status=Report.Status.RESOLVED, resolved_at=timezone.now(), resolved_by=actor, resolution_note=note
    )


def hide(target, *, actor, reason: str, report: Report | None = None) -> None:
    reason = _clean_reason(reason)
    with transaction.atomic():
        if isinstance(target, Discovery):
            Discovery.objects.filter(pk=target.pk).update(
                is_hidden=True, hidden_reason=reason, hidden_at=timezone.now()
            )
        else:
            type(target).objects.filter(pk=target.pk).update(visibility=Visibility.HIDDEN)
        ModerationEvent.objects.create(
            actor=actor, action=ModerationEvent.Action.HIDE, report=report, reason=reason, **target_kwargs(target)
        )
        _close_reports(target, actor, f"Hidden: {reason}", report)


def restore(target, *, actor, reason: str, report: Report | None = None) -> None:
    reason = _clean_reason(reason)
    with transaction.atomic():
        if isinstance(target, Discovery):
            Discovery.objects.filter(pk=target.pk).update(is_hidden=False, hidden_reason="", hidden_at=None)
        else:
            type(target).objects.filter(pk=target.pk).update(visibility=Visibility.VISIBLE)
        ModerationEvent.objects.create(
            actor=actor, action=ModerationEvent.Action.RESTORE, report=report, reason=reason, **target_kwargs(target)
        )
        _close_reports(target, actor, f"Restored: {reason}", report)


def resolve(report: Report, *, actor, reason: str) -> None:
    reason = _clean_reason(reason)
    with transaction.atomic():
        Report.objects.filter(pk=report.pk).update(
            status=Report.Status.RESOLVED, resolved_at=timezone.now(), resolved_by=actor, resolution_note=reason
        )
        ModerationEvent.objects.create(
            actor=actor,
            action=ModerationEvent.Action.RESOLVE,
            report=report,
            reason=reason,
            **target_kwargs(report.target),
        )
