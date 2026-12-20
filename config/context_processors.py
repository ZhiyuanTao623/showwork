from django.conf import settings


def site(request):
    context = {
        "PROOF_SITE_NAME": settings.PROOF_SITE_NAME,
        "PROOF_TAGLINE": settings.PROOF_TAGLINE,
        "unread_notifications": 0,
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from discussion.models import Notification

        context["unread_notifications"] = Notification.objects.filter(recipient=user, read_at__isnull=True).count()
    return context
