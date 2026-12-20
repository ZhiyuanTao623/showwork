from django.contrib import admin

from moderation.models import ModerationEvent, Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("id", "reason", "target_type", "reporter", "status", "created_at")
    list_filter = ("status", "reason")
    readonly_fields = [f.name for f in Report._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(ModerationEvent)
class ModerationEventAdmin(admin.ModelAdmin):
    """The audit trail is append-only: no edits, no deletions."""

    list_display = ("created_at", "action", "actor", "discovery", "thread", "reply", "reason")
    list_filter = ("action",)
    readonly_fields = [f.name for f in ModerationEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
