from django.urls import path

from discussion import views

app_name = "discussion"

urlpatterns = [
    path("d/<str:public_id>/v/<int:number>/threads/", views.create_thread, name="create_thread"),
    path("threads/<int:thread_id>/replies/", views.create_reply, name="create_reply"),
    path("threads/<int:thread_id>/delete/", views.delete_thread, name="delete_thread"),
    path("replies/<int:reply_id>/delete/", views.delete_reply, name="delete_reply"),
    path("t/<int:thread_id>/", views.thread_permalink, name="thread"),
    path("notifications/<int:pk>/", views.open_notification, name="open_notification"),
    path("notifications/read-all/", views.mark_all_read, name="mark_all_read"),
]
