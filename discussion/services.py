"""Creating and deleting discussion posts, and the notifications they trigger."""

from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone

from discussion.models import Notification, Reply, Thread
from research.models import Material, Version
from research.validators import https_url_error

BODY_MAX = 5000


class DiscussionError(Exception):
    pass


def _clean_body(body: str) -> str:
    body = (body or "").replace("\r\n", "\n").replace("\x00", "").strip()
    if not body:
        raise DiscussionError("Write something before posting.")
    if len(body) > BODY_MAX:
        raise DiscussionError(f"Keep posts under {BODY_MAX} characters.")
    return body


def _notify(recipients, *, actor, event, thread, reply=None) -> None:
    """Create one notification per distinct recipient, never for the actor."""
    seen = set()
    for user in recipients:
        if user is None or user.pk == actor.pk or user.pk in seen:
            continue
        seen.add(user.pk)
        try:
            with transaction.atomic():
                Notification.objects.create(recipient=user, actor=actor, event=event, thread=thread, reply=reply)
        except IntegrityError:
            pass  # already notified about this exact event


def start_thread(*, version: Version, author, kind: str, body: str, material_id=None, evidence_url: str = "") -> Thread:
    discovery = version.discovery
    if not discovery.is_public:
        raise DiscussionError("This discovery is not open for discussion.")
    if discovery.current_version_id != version.pk:
        raise DiscussionError("Start new threads on the latest version.")
    if kind not in Thread.Kind.values:
        raise DiscussionError("Choose a type of post.")
    material = None
    if material_id:
        # The artifact must belong to this exact version (no cross-version references).
        try:
            material_uuid = uuid.UUID(str(material_id))
        except ValueError:
            raise DiscussionError("That artifact is not part of this version.") from None
        material = Material.objects.filter(pk=material_uuid, version=version).first()
        if material is None:
            raise DiscussionError("That artifact is not part of this version.")
    evidence_url = (evidence_url or "").strip()
    if evidence_url:
        if kind != Thread.Kind.REPLICATION:
            evidence_url = ""
        elif problem := https_url_error(evidence_url):
            raise DiscussionError(f"Evidence link: {problem}")
    with transaction.atomic():
        thread = Thread.objects.create(
            version=version,
            material=material,
            author=author,
            kind=kind,
            body=_clean_body(body),
            evidence_url=evidence_url,
        )
        _notify([discovery.owner], actor=author, event=Notification.Event.NEW_THREAD, thread=thread)
    return thread


def add_reply(*, thread: Thread, author, body: str, parent_id=None) -> Reply:
    discovery = thread.version.discovery
    if not discovery.is_public:
        raise DiscussionError("This discovery is not open for discussion.")
    parent = None
    if parent_id:
        parent = Reply.objects.select_related("author").filter(pk=parent_id, thread=thread).first()
        if parent is None:
            raise DiscussionError("You can only reply to posts in the same thread.")
    with transaction.atomic():
        reply = Reply.objects.create(thread=thread, parent=parent, author=author, body=_clean_body(body))
        recipients = [thread.author]
        if parent is not None:
            recipients.append(parent.author)
        _notify(recipients, actor=author, event=Notification.Event.REPLY, thread=thread, reply=reply)
    return reply


def delete_post(post, user) -> None:
    """Replace the author's own text with a tombstone; replies stay attached."""
    if post.author_id != user.pk:
        raise PermissionError("You can only delete your own posts.")
    if post.deleted_at:
        return
    post.body = ""
    post.deleted_at = timezone.now()
    fields = ["body", "deleted_at"]
    if isinstance(post, Thread):
        post.evidence_url = ""
        fields.append("evidence_url")
    post.save(update_fields=fields)
