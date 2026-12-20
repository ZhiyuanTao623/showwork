from django.urls import path

from research import views

app_name = "research"

urlpatterns = [
    path("", views.explore, name="explore"),
    path("og.png", views.site_card, name="site_card"),
    path("d/<str:public_id>/v/<int:number>/card.png", views.version_card, name="version_card"),
    path("new/", views.new_draft, name="new"),
    path("drafts/<uuid:draft_id>/", views.draft_edit, name="draft"),
    path("drafts/<uuid:draft_id>/preview/", views.draft_preview, name="draft_preview"),
    path("drafts/<uuid:draft_id>/publish/", views.draft_publish, name="draft_publish"),
    path("drafts/<uuid:draft_id>/discard/", views.draft_discard, name="draft_discard"),
    path(
        "drafts/<uuid:draft_id>/materials/<uuid:material_id>/upload/",
        views.material_upload,
        name="material_upload",
    ),
    path("drafts/<uuid:draft_id>/files/<uuid:material_id>/", views.draft_file, name="draft_file"),
    path("d/<str:public_id>/", views.discovery_detail, name="discovery"),
    path("d/<str:public_id>/v/<int:number>/", views.discovery_detail, name="version"),
    path(
        "d/<str:public_id>/v/<int:number>/files/<uuid:material_id>/",
        views.version_file,
        name="version_file",
    ),
    path("d/<str:public_id>/revise/", views.revise, name="revise"),
    path("d/<str:public_id>/withdraw/", views.withdraw, name="withdraw"),
]
