from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from config import views

admin.site.site_header = f"{settings.PROOF_SITE_NAME} administration"
admin.site.site_title = f"{settings.PROOF_SITE_NAME} admin"

urlpatterns = [
    path(settings.PROOF_ADMIN_PATH, admin.site.urls),
    path("healthz", views.healthz, name="healthz"),
    path("", include("accounts.urls")),
    path("", include("discussion.urls")),
    path("", include("moderation.urls")),
    path("", include("research.urls")),
]

handler400 = "config.views.bad_request"
handler403 = "config.views.permission_denied"
handler404 = "config.views.page_not_found"
handler500 = "config.views.server_error"
