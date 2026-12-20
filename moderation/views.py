from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config import ratelimit
from discussion.models import Reply, Thread, Visibility
from moderation import services
from moderation.models import ModerationEvent, Report
from research.models import Discovery


def staff_required(view):
    """Anonymous users go to sign-in; signed-in non-staff get 403."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def _target_url(target) -> str:
    if isinstance(target, Discovery):
        return target.get_absolute_url()
    return target.get_absolute_url()


def _target_visible_to_reporter(target, user) -> bool:
    discovery = (
        target
        if isinstance(target, Discovery)
        else (target.version.discovery if isinstance(target, Thread) else target.thread.version.discovery)
    )
    return discovery.can_view_content(user)


@login_required
def report(request, target_type: str, target_id: str):
    target = services.resolve_target(target_type, target_id)
    if target is None or not _target_visible_to_reporter(target, request.user):
        raise Http404
    error = None
    if request.method == "POST":
        if not ratelimit.allow("report", ratelimit.user_key(request)):
            error = "You have filed many reports recently. Please wait before filing another."
        else:
            try:
                services.file_report(
                    reporter=request.user,
                    target=target,
                    reason=request.POST.get("reason", ""),
                    details=request.POST.get("details", ""),
                )
            except services.ModerationError as exc:
                error = str(exc)
            else:
                messages.success(request, "Thank you. Moderators will review this report.")
                return redirect(_target_url(target))
    return render(
        request,
        "moderation/report_form.html",
        {
            "target": target,
            "target_type": target_type,
            "target_id": target_id,
            "reasons": Report.Reason.choices,
            "error": error,
            "selected": request.POST.get("reason", ""),
            "details": request.POST.get("details", ""),
        },
        status=400 if error else 200,
    )


@staff_required
def queue(request):
    open_reports = list(
        Report.objects.filter(status=Report.Status.OPEN)
        .select_related(
            "reporter",
            "discovery__owner",
            "discovery__current_version",
            "thread__author",
            "thread__version__discovery",
            "reply__author",
            "reply__thread__version__discovery",
        )
        .order_by("created_at")
    )
    return render(
        request,
        "moderation/queue.html",
        {
            "open_reports": open_reports,
            "hidden_discoveries": Discovery.objects.filter(is_hidden=True).select_related("owner", "current_version"),
            "hidden_threads": Thread.objects.filter(visibility=Visibility.HIDDEN).select_related(
                "author", "version__discovery"
            ),
            "hidden_replies": Reply.objects.filter(visibility=Visibility.HIDDEN).select_related(
                "author", "thread__version__discovery"
            ),
            "events": ModerationEvent.objects.select_related("actor", "discovery", "thread", "reply")[:40],
            "resolved": Report.objects.filter(status=Report.Status.RESOLVED).select_related("resolved_by")[:20],
        },
    )


@staff_required
@require_POST
def act(request):
    action = request.POST.get("action", "")
    reason = request.POST.get("reason", "")
    report = None
    if request.POST.get("report"):
        report = get_object_or_404(Report, pk=request.POST["report"])
    target = services.resolve_target(request.POST.get("target_type", ""), request.POST.get("target_id", ""))
    if target is None and report is not None:
        target = report.target
    if target is None:
        raise Http404
    try:
        if action == "hide":
            services.hide(target, actor=request.user, reason=reason, report=report)
            messages.success(request, "Content hidden. The action was recorded.")
        elif action == "restore":
            services.restore(target, actor=request.user, reason=reason, report=report)
            messages.success(request, "Content restored. The action was recorded.")
        elif action == "resolve" and report is not None:
            services.resolve(report, actor=request.user, reason=reason)
            messages.success(request, "Report resolved without changes.")
        else:
            messages.error(request, "Unknown moderation action.")
    except services.ModerationError as exc:
        messages.error(request, str(exc))
    return redirect("moderation:queue")
