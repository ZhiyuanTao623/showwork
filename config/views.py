"""Site-wide views: health check and friendly error pages."""

from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render


def healthz(request):
    """Liveness/readiness probe: confirms the database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # pragma: no cover - only reached when the DB is down
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


def bad_request(request, exception=None):
    return render(request, "errors/400.html", status=400)


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)


def server_error(request):
    # Rendered without context processors so a broken database cannot cascade.
    from django.conf import settings
    from django.template import loader

    try:
        body = loader.get_template("errors/500.html").render({"PROOF_SITE_NAME": settings.PROOF_SITE_NAME})
    except Exception:  # pragma: no cover
        body = "<h1>Server error</h1>"
    return HttpResponse(body, status=500)


def csrf_failure(request, reason=""):
    return render(request, "errors/403_csrf.html", {"reason": reason}, status=403)
