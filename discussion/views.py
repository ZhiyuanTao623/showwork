from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from config import ratelimit
from discussion import services
from discussion.models import Notification, Reply, Thread
from research.models import Discovery, Version


def _back(version, anchor: str = "discussion"):
    return redirect(f"{version.get_absolute_url()}#{anchor}")


@login_required
@require_POST
def create_thread(request, public_id: str, number: int):
    discovery = get_object_or_404(Discovery, public_id=public_id)
    version = get_object_or_404(Version.objects.select_related("discovery__owner"), discovery=discovery, number=number)
    if not ratelimit.allow("comment", ratelimit.user_key(request)):
        messages.error(request, "You are posting very quickly. Please wait a few minutes.")
        return _back(version, "new-thread")
    try:
        thread = services.start_thread(
            version=version,
            author=request.user,
            kind=request.POST.get("kind", ""),
            body=request.POST.get("body", ""),
            material_id=request.POST.get("material") or None,
            evidence_url=request.POST.get("evidence_url", ""),
        )
    except services.DiscussionError as exc:
        messages.error(request, str(exc))
        return _back(version, "new-thread")
    return _back(version, thread.anchor)


@login_required
@require_POST
def create_reply(request, thread_id: int):
    thread = get_object_or_404(Thread.objects.select_related("version__discovery", "author"), pk=thread_id)
    if not ratelimit.allow("comment", ratelimit.user_key(request)):
        messages.error(request, "You are posting very quickly. Please wait a few minutes.")
        return _back(thread.version, thread.anchor)
    parent_raw = request.POST.get("parent") or None
    try:
        parent_id = int(parent_raw) if parent_raw else None
    except ValueError:
        parent_id = -1
    try:
        reply = services.add_reply(
            thread=thread, author=request.user, body=request.POST.get("body", ""), parent_id=parent_id
        )
    except services.DiscussionError as exc:
        messages.error(request, str(exc))
        return _back(thread.version, thread.anchor)
    return _back(thread.version, reply.anchor)


@login_required
@require_POST
def delete_thread(request, thread_id: int):
    thread = get_object_or_404(Thread.objects.select_related("version__discovery"), pk=thread_id)
    try:
        services.delete_post(thread, request.user)
    except PermissionError:
        raise PermissionDenied from None
    messages.success(request, "Your post was deleted. Replies remain visible.")
    return _back(thread.version, thread.anchor)


@login_required
@require_POST
def delete_reply(request, reply_id: int):
    reply = get_object_or_404(Reply.objects.select_related("thread__version__discovery"), pk=reply_id)
    try:
        services.delete_post(reply, request.user)
    except PermissionError:
        raise PermissionDenied from None
    messages.success(request, "Your reply was deleted.")
    return _back(reply.thread.version, reply.anchor)


def thread_permalink(request, thread_id: int):
    thread = get_object_or_404(Thread.objects.select_related("version__discovery"), pk=thread_id)
    return redirect(thread.get_absolute_url())


@login_required
def open_notification(request, pk: int):
    notification = get_object_or_404(
        Notification.objects.select_related("thread__version__discovery", "reply"),
        pk=pk,
        recipient=request.user,
    )
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    if not notification.thread.version.discovery.can_view_content(request.user):
        raise Http404
    return redirect(notification.target_url)


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(Q(recipient=request.user) & Q(read_at__isnull=True)).update(read_at=timezone.now())
    messages.success(request, "All notifications marked as read.")
    return redirect("accounts:dashboard")
