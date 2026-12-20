from django.contrib.auth.models import AbstractUser, UserManager
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower
from django.urls import reverse

from research.validators import validate_https_url

HANDLE_PATTERN = r"^[a-z0-9](?:[a-z0-9_-]{1,28})[a-z0-9]$"

handle_validator = RegexValidator(
    HANDLE_PATTERN,
    "Use 3–30 lowercase letters, numbers, hyphens or underscores, starting and ending with a letter or number.",
)

# Handles that would collide with routes or impersonate the platform.
RESERVED_HANDLES = frozenset(
    {
        "admin",
        "administrator",
        "staff",
        "moderator",
        "moderators",
        "support",
        "help",
        "root",
        "system",
        "proof",
        "official",
        "me",
        "new",
        "drafts",
        "login",
        "logout",
        "signup",
        "settings",
        "api",
        "static",
        "media",
        "about",
        "anonymous",
        "null",
        "undefined",
        "synthetic-example",
    }
)


class ProofUserManager(UserManager):
    def get_by_natural_key(self, username):
        return self.get(username__iexact=username)


class User(AbstractUser):
    """An account. ``username`` is the public, stable handle (e.g. ``alice``)."""

    username = models.CharField(
        "handle",
        max_length=30,
        unique=True,
        validators=[handle_validator],
        help_text="Your public handle. It appears in links and cannot be changed later.",
        error_messages={"unique": "That handle is already taken."},
    )
    display_name = models.CharField(max_length=80, blank=True)
    bio = models.TextField(max_length=1000, blank=True)
    link = models.CharField(
        "research link",
        max_length=500,
        blank=True,
        validators=[validate_https_url],
        help_text="Optional HTTPS link to your lab page, homepage or ORCID.",
    )
    # Set only by the development-only synthetic example command.
    is_synthetic = models.BooleanField(default=False, editable=False)

    objects = ProofUserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("username"), name="accounts_user_handle_ci_unique"),
        ]

    @property
    def handle(self) -> str:
        return self.username

    @property
    def public_name(self) -> str:
        return self.display_name or f"@{self.username}"

    def get_absolute_url(self) -> str:
        return reverse("accounts:profile", args=[self.username])

    def __str__(self) -> str:
        return f"@{self.username}"
