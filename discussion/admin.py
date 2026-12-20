from django.contrib import admin

from discussion.models import Notification, Reply, Thread


@admin.register(Thread)
class ThreadAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "author", "version", "visibility", "created_at", "deleted_at")
    list_filter = ("kind", "visibility")
    search_fields = ("body", "author__username")
    readonly_fields = ("version", "material", "author", "kind", "body", "evidence_url", "created_at", "deleted_at")
    fields = readonly_fields + ("visibility",)

    def has_add_permission(self, request):
        return False


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ("id", "author", "thread", "visibility", "created_at", "deleted_at")
    list_filter = ("visibility",)
    search_fields = ("body", "author__username")
    readonly_fields = ("thread", "parent", "author", "body", "created_at", "deleted_at")
    fields = readonly_fields + ("visibility",)

    def has_add_permission(self, request):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "event", "actor", "created_at", "read_at")
    list_filter = ("event",)
    readonly_fields = [f.name for f in Notification._meta.fields]

    def has_add_permission(self, request):
        return False
