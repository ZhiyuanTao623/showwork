from django.urls import path

from moderation import views

app_name = "moderation"

urlpatterns = [
    path("report/<str:target_type>/<str:target_id>/", views.report, name="report"),
    path("staff/", views.queue, name="queue"),
    path("staff/act/", views.act, name="act"),
]
