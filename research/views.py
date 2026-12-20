from __future__ import annotations

import base64
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from config import ratelimit
from discussion.models import Thread
from discussion.queries import annotate_discussion_count, annotate_version_counts, threads_for_version
from research import services
from research.models import Discovery, Draft, Material, Version
from research.presenters import build_doc
from research.uploads import human_size, oversize_fields
from research.validation import advice_for, validate_draft
from research.weights import WeightsPolicy

logger = logging.getLogger(__name__)

PAGE_SIZE = 20


def absolute(request, path: str) -> str:
    if settings.PROOF_PUBLIC_ORIGIN:
        return settings.PROOF_PUBLIC_ORIGIN + path
    return request.build_absolute_uri(path)


def wants_json(request) -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


# ---------------------------------------------------------------------------
# Explore
# ---------------------------------------------------------------------------


def explore(request):
    q = " ".join(request.GET.get("q", "").split())[:200]
    tag = request.GET.get("tag", "").strip().lower()[:40]

    discoveries = Discovery.objects.public().select_related("owner", "current_version")
    if tag:
        discoveries = discoveries.filter(current_version__tags__slug=tag)
    for term in q.split()[:8]:
        handle = term.lstrip("@")
        discoveries = discoveries.filter(
            Q(current_version__insight__icontains=term)
            | Q(current_version__title__icontains=term)
            | Q(current_version__tags_text__icontains=term.lstrip("#"))
            | Q(owner__username__icontains=handle)
        )
    discoveries = annotate_discussion_count(discoveries).order_by("-created_at", "-pk")

    page = Paginator(discoveries, PAGE_SIZE).get_page(request.GET.get("page"))
    items = list(page.object_list)
    prefetch_related_objects(
        items,
        Prefetch("current_version__materials", queryset=Material.objects.select_related("stored_file")),
    )

    params = {k: v for k, v in (("q", q), ("tag", tag)) if v}
    any_published = bool(items) or Discovery.objects.public().exists()
    return render(
        request,
        "research/explore.html",
        {
            "page": page,
            "discoveries": items,
            "q": q,
            "tag": tag,
            "filter_params": params,
            "is_filtered": bool(params),
            "any_published": any_published,
            "site_url": absolute(request, reverse("research:explore")),
            "site_card_url": absolute(request, reverse("research:site_card")),
        },
    )


# ---------------------------------------------------------------------------
# Discovery pages and downloads
# ---------------------------------------------------------------------------


def _discovery_or_404(public_id: str) -> Discovery:
    return get_object_or_404(Discovery.objects.select_related("owner", "current_version"), public_id=public_id)


def _unavailable(request, discovery: Discovery):
    """Minimal notice for withdrawn or hidden discoveries. No content leaks."""
    status = 410 if discovery.is_withdrawn else 404
    return render(request, "research/unavailable.html", {"discovery": discovery}, status=status)


def discovery_detail(request, public_id: str, number: int | None = None):
    discovery = _discovery_or_404(public_id)
    if not discovery.can_view_content(request.user) or discovery.current_version is None:
        return _unavailable(request, discovery)

    latest = discovery.current_version
    if number is None:
        version = latest
    else:
        version = get_object_or_404(Version, discovery=discovery, number=number)

    materials = list(version.materials.select_related("stored_file"))

    def href_for(material: Material) -> str | None:
        if material.is_upload:
            return reverse("research:version_file", args=[discovery.public_id, version.number, material.id])
        return material.url

    doc = build_doc(
        version,
        author=discovery.owner,
        materials=materials,
        href_for=href_for,
        number=version.number,
        date=version.published_at,
        request=request,
    )
    versions = list(annotate_version_counts(discovery.versions.all()).order_by("-number"))
    threads = list(threads_for_version(version))
    earlier = [v for v in versions if v.pk != version.pk and (v.thread_count or v.reply_count)]
    thread_targets = [m for m in materials if not m.is_blank]

    latest_path = discovery.get_absolute_url()
    version_path = version.get_absolute_url()
    is_owner = request.user.is_authenticated and request.user.pk == discovery.owner_id
    open_revision = None
    if is_owner:
        open_revision = Draft.objects.filter(owner=request.user, discovery=discovery, state=Draft.State.EDITING).first()

    return render(
        request,
        "research/discovery_detail.html",
        {
            "discovery": discovery,
            "version": version,
            "latest": latest,
            "is_latest": version.pk == latest.pk,
            "doc": doc,
            "versions": versions,
            "threads": threads,
            "earlier_discussions": earlier,
            "thread_targets": thread_targets,
            "thread_kinds": Thread.Kind.choices,
            "latest_url": absolute(request, latest_path),
            "version_url": absolute(request, version_path),
            "canonical_url": absolute(request, latest_path if version.pk == latest.pk else version_path),
            "card_url": absolute(request, reverse("research:version_card", args=[discovery.public_id, version.number])),
            "is_owner": is_owner,
            "open_revision": open_revision,
            "just_published": request.GET.get("published") == "1" and is_owner,
        },
    )


OG_CARD_REVISION = 2  # bump to invalidate cached share cards after a design change


def _public_domain(request) -> str:
    from urllib.parse import urlsplit

    if settings.PROOF_PUBLIC_ORIGIN:
        return urlsplit(settings.PROOF_PUBLIC_ORIGIN).hostname or ""
    return request.get_host().split(":")[0]


def _png_response(png: bytes):
    response = HttpResponse(png, content_type="image/png")
    response["Cache-Control"] = "public, max-age=86400"
    return response


def version_card(request, public_id: str, number: int):
    """Share card for one published version. Never rendered for hidden or withdrawn work."""
    from django.core.cache import cache

    from research import og
    from research.templatetags.proof import evidence_chips

    discovery = _discovery_or_404(public_id)
    if not discovery.is_public:
        raise Http404
    version = get_object_or_404(
        Version.objects.prefetch_related("materials__stored_file"), discovery=discovery, number=number
    )
    domain = _public_domain(request)
    import hashlib

    # Everything drawn on the card is part of the key, so a renamed author or a
    # changed site name never serves a stale image.
    signature = "|".join([settings.PROOF_SITE_NAME, domain, discovery.owner.username, discovery.owner.display_name])
    key = f"og-card:{OG_CARD_REVISION}:{version.pk}:{hashlib.sha256(signature.encode()).hexdigest()[:16]}"
    png = cache.get(key)
    if png is None:
        owner = discovery.owner
        handle = f"@{owner.username}"
        name = owner.display_name.strip()
        byline = f"{name}  {handle}" if name and og.can_render(name, og.SANS) else handle
        published = timezone.localtime(version.published_at)
        meta = f"Version {version.number} · {published:%b} {published.day}, {published.year}"
        chips = [og.Chip(c["text"], warn=c["css"] == "chip-warn") for c in evidence_chips(version)]
        png = og.render_discovery_card(
            site_name=settings.PROOF_SITE_NAME,
            domain=domain,
            insight=version.insight,
            byline=byline,
            meta=meta,
            chips=chips,
        )
        cache.set(key, png, 60 * 60 * 24 * 7)
    return _png_response(png)


def site_card(request):
    from django.core.cache import cache

    from research import og

    domain = _public_domain(request)
    key = f"og-site:{OG_CARD_REVISION}:{settings.PROOF_SITE_NAME}:{settings.PROOF_TAGLINE}:{domain}"
    png = cache.get(key)
    if png is None:
        png = og.render_site_card(site_name=settings.PROOF_SITE_NAME, domain=domain, tagline=settings.PROOF_TAGLINE)
        cache.set(key, png, 60 * 60 * 24 * 7)
    return _png_response(png)


def _file_response(stored):
    if not stored.is_ready:
        raise Http404("File not available")
    try:
        handle = services.private_storage().open(stored.key, "rb")
    except FileNotFoundError:
        logger.error("Stored bytes missing for %s (%s)", stored.pk, stored.key)
        raise Http404("File not available") from None
    response = FileResponse(
        handle,
        as_attachment=True,
        filename=stored.original_name,
        content_type="application/octet-stream",
    )
    # Untrusted uploads are always downloads: never rendered, never executed.
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-cache"
    if stored.sha256:
        response["ETag"] = f'"{stored.sha256}"'
        digest = base64.b64encode(bytes.fromhex(stored.sha256)).decode()
        response["Repr-Digest"] = f"sha-256=:{digest}:"
    return response


def version_file(request, public_id: str, number: int, material_id):
    discovery = _discovery_or_404(public_id)
    if not discovery.can_view_content(request.user):
        return _unavailable(request, discovery)
    version = get_object_or_404(Version, discovery=discovery, number=number)
    material = get_object_or_404(
        Material.objects.select_related("stored_file"),
        pk=material_id,
        version=version,
        stored_file__isnull=False,
    )
    return _file_response(material.stored_file)


@login_required
def draft_file(request, draft_id, material_id):
    draft = get_object_or_404(Draft, pk=draft_id, owner=request.user)
    material = get_object_or_404(
        Material.objects.select_related("stored_file"), pk=material_id, draft=draft, stored_file__isnull=False
    )
    response = _file_response(material.stored_file)
    response["X-Robots-Tag"] = "noindex"
    return response


# ---------------------------------------------------------------------------
# Composer
# ---------------------------------------------------------------------------


@login_required
def new_draft(request):
    draft = services.new_draft(request.user)
    return redirect(draft)


def _own_draft(request, draft_id) -> Draft:
    return get_object_or_404(
        Draft.objects.select_related("discovery", "source_version"), pk=draft_id, owner=request.user
    )


def _draft_doc(request, draft: Draft, materials):
    def href_for(material: Material) -> str | None:
        if material.is_upload:
            return reverse("research:draft_file", args=[draft.pk, material.id])
        return material.url

    number = (draft.source_version.number + 1) if draft.source_version_id else 1
    return build_doc(
        draft,
        author=draft.owner,
        materials=materials,
        href_for=href_for,
        number=number,
        date=None,
        is_preview=True,
        request=request,
    )


def _composer_context(request, draft: Draft, *, show_errors: bool = False):
    materials = list(draft.materials.select_related("stored_file").order_by("position", "id"))
    issues = validate_draft(draft, materials)
    by_role = {role: [m for m in materials if m.role == role] for role in Material.Role.values}
    return {
        "draft": draft,
        "materials": by_role,
        "issues": issues,
        "errors": {issue.key: issue.message for issue in issues} if show_errors else {},
        "show_errors": show_errors,
        "doc": _draft_doc(request, draft, materials),
        "weights_choices": WeightsPolicy.choices,
        "kind_choices": Material.Kind.choices,
        "max_upload": human_size(settings.PROOF_MAX_UPLOAD_BYTES),
        "max_upload_bytes": settings.PROOF_MAX_UPLOAD_BYTES,
        "quota_used": human_size(services.quota_used(request.user)),
        "quota_total": human_size(settings.PROOF_ACCOUNT_QUOTA_BYTES),
    }


@login_required
def draft_edit(request, draft_id):
    draft = _own_draft(request, draft_id)
    if draft.state == Draft.State.PUBLISHED:
        if draft.published_version_id:
            messages.info(request, "That draft has been published. Here is the public page.")
            return redirect(draft.published_version)
        raise Http404
    if request.method == "POST":
        return _save_draft(request, draft)
    context = _composer_context(request, draft, show_errors=request.GET.get("check") == "1")
    response = render(request, "research/composer.html", context)
    response["X-Robots-Tag"] = "noindex"
    return response


def _save_draft(request, draft: Draft):
    try:
        expected = int(request.POST.get("revision", ""))
    except ValueError:
        return HttpResponseBadRequest("Missing draft revision.")
    action = request.POST.get("action", "save")
    focus = ""
    notices: list[str] = []
    structural = False
    try:
        draft = services.save_draft(draft, request.POST, expected)
        # Files submitted with the form (the no-JavaScript path).
        oversize = oversize_fields(request)
        for material in list(draft.materials.all()):
            key = f"m-{material.id}-file"
            if key in oversize:
                notices.append(
                    f"A file was larger than the {human_size(settings.PROOF_MAX_UPLOAD_BYTES)} limit "
                    "and was not uploaded. Use an HTTPS link for large files."
                )
            elif key in request.FILES:
                if not ratelimit.allow("upload", ratelimit.user_key(request)):
                    notices.append("Too many uploads in a short time. Please wait and try again.")
                    continue
                try:
                    services.attach_upload(draft, material, request.FILES[key])
                except services.UploadError as exc:
                    notices.append(str(exc))
        kind, _, arg = action.partition(":")
        if kind == "add":
            role, _, source = arg.partition(":")
            material = services.add_material(draft, role, draft.revision, source or Material.Source.FILE)
            focus, structural = f"mat-{material.id}", True
        elif kind in {"remove", "up", "down"}:
            material = get_object_or_404(Material, pk=arg, draft=draft)
            if kind == "remove":
                services.remove_material(draft, material, draft.revision)
                focus = f"section-{material.role}"
            else:
                services.move_material(draft, material, 1 if kind == "down" else -1, draft.revision)
                focus = f"mat-{material.id}"
            structural = True
    except services.ConflictError as exc:
        if wants_json(request):
            return JsonResponse({"ok": False, "conflict": True, "error": str(exc)}, status=409)
        messages.error(request, str(exc))
        return redirect(draft)
    except services.ServiceError as exc:
        notices.append(str(exc))
    except (ValueError, Material.DoesNotExist):
        return HttpResponseBadRequest("Unknown item.")

    draft.refresh_from_db()
    if action == "review" and not notices:
        review_url = reverse("research:draft_publish", args=[draft.pk])
        if wants_json(request):
            return JsonResponse({"ok": True, "revision": draft.revision, "redirect": review_url})
        return redirect(review_url)

    if wants_json(request):
        context = _composer_context(request, draft)
        payload = {
            "ok": True,
            "revision": draft.revision,
            "saved_at": timezone.localtime(draft.updated_at).strftime("%H:%M:%S"),
            "checklist_html": render_to_string("research/composer/_checklist.html", context, request),
            "notices": notices,
        }
        if structural:
            payload["region_html"] = render_to_string("research/composer/_region.html", context, request)
            payload["focus"] = focus
        return JsonResponse(payload)

    for notice in notices:
        messages.error(request, notice)
    if action == "save" and not notices:
        messages.success(request, "Draft saved.")
    url = draft.get_absolute_url()
    return redirect(f"{url}#{focus}" if focus else url)


@login_required
def draft_preview(request, draft_id):
    draft = _own_draft(request, draft_id)
    if not draft.is_editing:
        raise Http404
    materials = list(draft.materials.select_related("stored_file"))
    response = render(
        request,
        "research/composer/_preview.html",
        {"doc": _draft_doc(request, draft, materials), "draft": draft},
    )
    response["X-Robots-Tag"] = "noindex"
    return response


@login_required
@require_POST
def material_upload(request, draft_id, material_id):
    """Upload one file for one draft item (used by the composer's JavaScript)."""
    draft = _own_draft(request, draft_id)
    material = get_object_or_404(Material, pk=material_id, draft=draft)
    limit = settings.PROOF_MAX_UPLOAD_BYTES
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        declared = 0
    if declared > limit + 64 * 1024:
        return JsonResponse(
            {
                "ok": False,
                "error": f"That file is larger than the {human_size(limit)} upload limit. "
                "Use an HTTPS link for large files.",
            },
            status=413,
        )
    if not ratelimit.allow("upload", ratelimit.user_key(request)):
        return JsonResponse(
            {"ok": False, "error": "Too many uploads in a short time. Please wait a minute."}, status=429
        )
    uploaded = request.FILES.get("file")  # parses the body; the size guard runs here
    if "file" in oversize_fields(request):
        return JsonResponse(
            {
                "ok": False,
                "error": f"That file is larger than the {human_size(limit)} upload limit. "
                "Use an HTTPS link for large files.",
            },
            status=413,
        )
    if uploaded is None:
        return JsonResponse({"ok": False, "error": "No file was received. Please try again."}, status=400)
    try:
        services.attach_upload(draft, material, uploaded)
    except services.UploadError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=exc.status)
    material = Material.objects.select_related("stored_file").get(pk=material.pk)
    draft.refresh_from_db()
    context = {**_composer_context(request, draft), "m": material}
    return JsonResponse(
        {
            "ok": True,
            "file": {
                "name": material.stored_file.original_name,
                "size": material.stored_file.size,
                "sha256": material.stored_file.sha256,
            },
            "label": material.label,
            "file_html": render_to_string("research/composer/_file_status.html", context, request),
            "checklist_html": render_to_string("research/composer/_checklist.html", context, request),
        }
    )


@login_required
def draft_publish(request, draft_id):
    draft = _own_draft(request, draft_id)
    if draft.state == Draft.State.PUBLISHED and draft.published_version_id:
        return redirect(draft.published_version)
    issues = None
    error = None
    if request.method == "POST":
        try:
            expected = int(request.POST.get("revision", ""))
        except ValueError:
            return HttpResponseBadRequest("Missing draft revision.")
        try:
            version = services.publish_draft(
                draft,
                expected_revision=expected,
                confirmed=request.POST.get("confirm") == "on",
                change_note=request.POST.get("change_note") if draft.is_revision else None,
            )
        except services.PublishFailed as exc:
            issues = exc.issues
        except services.ConflictError as exc:
            error = str(exc)
        else:
            # The discovery page shows the confirmation with the share link.
            return redirect(f"{version.discovery.get_absolute_url()}?published=1")
        draft.refresh_from_db()

    materials = list(draft.materials.select_related("stored_file"))
    if issues is None:
        issues = validate_draft(draft, materials)
    blocking = [i for i in issues if i.key != "confirm"]
    blocking_hard = [i for i in blocking if i.key != "change_note"]
    response = render(
        request,
        "research/review.html",
        {
            "draft": draft,
            "doc": _draft_doc(request, draft, materials),
            "issues": issues,
            "blocking": blocking,
            "blocking_hard": blocking_hard,
            "confirm_error": any(i.key == "confirm" for i in issues),
            "advice": advice_for(draft, materials),
            "error": error,
        },
        status=400 if (request.method == "POST") else 200,
    )
    response["X-Robots-Tag"] = "noindex"
    return response


@login_required
def draft_discard(request, draft_id):
    draft = _own_draft(request, draft_id)
    if not draft.is_editing:
        raise Http404
    if request.method == "POST":
        services.discard_draft(draft)
        messages.success(request, "Draft discarded.")
        return redirect("accounts:dashboard")
    return render(request, "research/discard_confirm.html", {"draft": draft})


# ---------------------------------------------------------------------------
# Revisions and withdrawal
# ---------------------------------------------------------------------------


@login_required
@require_POST
def revise(request, public_id: str):
    discovery = _discovery_or_404(public_id)
    if discovery.owner_id != request.user.pk:
        raise PermissionDenied
    try:
        draft = services.create_revision(discovery, request.user)
    except services.ServiceError as exc:
        messages.error(request, str(exc))
        return redirect(discovery)
    return redirect(draft)


@login_required
def withdraw(request, public_id: str):
    discovery = _discovery_or_404(public_id)
    if discovery.owner_id != request.user.pk:
        raise PermissionDenied
    if discovery.is_withdrawn:
        return redirect(discovery)
    error = None
    if request.method == "POST":
        if request.POST.get("confirm") != "on":
            error = "Tick the box to confirm you understand what withdrawing does."
        else:
            try:
                services.withdraw_discovery(discovery, request.user, request.POST.get("reason", ""))
            except services.ServiceError as exc:
                error = str(exc)
            else:
                messages.success(request, "The discovery has been withdrawn.")
                return redirect("accounts:dashboard")
    return render(
        request,
        "research/withdraw_confirm.html",
        {"discovery": discovery, "error": error, "reason": request.POST.get("reason", "")},
        status=400 if error else 200,
    )
