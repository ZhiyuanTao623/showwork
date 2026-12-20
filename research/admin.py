from django.contrib import admin

from research.models import Discovery, Draft, Material, StoredFile, Tag, Version


class ReadOnlyMaterialInline(admin.TabularInline):
    model = Material
    extra = 0
    can_delete = False
    fields = ("role", "kind", "label", "stored_file", "url", "revision", "position")
    readonly_fields = fields
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Discovery)
class DiscoveryAdmin(admin.ModelAdmin):
    list_display = ("public_id", "owner", "status", "is_hidden", "created_at", "current_version")
    list_filter = ("status", "is_hidden")
    search_fields = ("public_id", "owner__username", "current_version__insight")
    readonly_fields = ("public_id", "owner", "created_at", "current_version", "withdrawn_at", "hidden_at")
    fields = (
        "public_id",
        "owner",
        "created_at",
        "current_version",
        "status",
        "withdrawn_at",
        "withdrawal_reason",
        "is_hidden",
        "hidden_at",
        "hidden_reason",
    )

    def has_add_permission(self, request):
        return False


@admin.register(Version)
class VersionAdmin(admin.ModelAdmin):
    """Versions are immutable snapshots; the admin only shows them."""

    list_display = ("__str__", "insight", "published_at")
    search_fields = ("discovery__public_id", "insight")
    inlines = [ReadOnlyMaterialInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Draft)
class DraftAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "state", "discovery", "updated_at")
    list_filter = ("state",)
    search_fields = ("owner__username",)
    inlines = [ReadOnlyMaterialInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(StoredFile)
class StoredFileAdmin(admin.ModelAdmin):
    list_display = ("original_name", "owner", "size", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("original_name", "sha256", "owner__username")
    readonly_fields = [f.name for f in StoredFile._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ("display_label", "role", "kind", "version", "draft")
    list_filter = ("role", "kind")
    readonly_fields = [f.name for f in Material._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register(Tag)
