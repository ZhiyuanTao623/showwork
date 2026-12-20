from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from accounts.forms import LoginForm, ProfileForm, SignupForm
from accounts.models import User
from config import ratelimit
from discussion.models import Notification
from discussion.queries import annotate_discussion_count
from research.models import Discovery, Draft


def _safe_next(request) -> str | None:
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return None


def signup(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST":
        if not ratelimit.allow("signup", ratelimit.client_ip(request)):
            form.add_error(None, "Too many sign-ups from this network recently. Please try again later.")
        elif form.is_valid():
            user = form.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, f"Welcome, @{user.username}.")
            return redirect(_safe_next(request) or "accounts:dashboard")
    return render(
        request,
        "accounts/signup.html",
        {"form": form, "next": _safe_next(request) or ""},
        status=400 if request.method == "POST" else 200,
    )


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        if not ratelimit.allow("login", ratelimit.client_ip(request)):
            form = self.authentication_form(request, initial={"username": request.POST.get("username", "")})
            return self.render_to_response(self.get_context_data(form=form, throttled=True), status=429)
        return super().post(request, *args, **kwargs)


@login_required
def dashboard(request):
    drafts = list(
        Draft.objects.filter(owner=request.user, state=Draft.State.EDITING)
        .select_related("discovery", "source_version")
        .prefetch_related("materials")
        .order_by("-updated_at")
    )
    published = list(
        annotate_discussion_count(
            Discovery.objects.filter(owner=request.user).select_related("current_version")
        ).order_by("-created_at")
    )
    open_revisions = {d.discovery_id: d for d in drafts if d.discovery_id}
    for discovery in published:
        discovery.open_revision = open_revisions.get(discovery.pk)
    notifications = list(
        Notification.objects.filter(recipient=request.user).select_related(
            "actor", "thread__version__discovery", "thread__author", "reply"
        )[:50]
    )
    return render(
        request,
        "accounts/dashboard.html",
        {"drafts": drafts, "published": published, "notifications": notifications},
    )


@login_required
def profile_edit(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile", request.user.username)
    return render(request, "accounts/profile_edit.html", {"form": form})


def profile(request, handle: str):
    person = get_object_or_404(User, username__iexact=handle, is_active=True)
    if person.username != handle:
        return redirect("accounts:profile", person.username, permanent=True)
    discoveries = list(
        annotate_discussion_count(
            Discovery.objects.public().filter(owner=person).select_related("owner", "current_version")
        )
        .prefetch_related("current_version__materials__stored_file")
        .order_by("-created_at")
    )
    return render(request, "accounts/profile.html", {"person": person, "discoveries": discoveries})
