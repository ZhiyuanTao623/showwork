from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "display_name", "is_staff", "is_active", "is_synthetic", "date_joined")
    list_filter = ("is_staff", "is_superuser", "is_active", "is_synthetic")
    search_fields = ("username", "display_name")
    readonly_fields = ("is_synthetic", "last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Public profile", {"fields": ("display_name", "bio", "link", "is_synthetic")}),
        ("Private", {"fields": ("email",)}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
