"""Input validators shared across apps.

External resources must be direct HTTPS links. The server never fetches them;
it only checks their shape.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

MAX_URL_LENGTH = 2000
_url_validator = URLValidator(schemes=["https"])


def https_url_error(value: str) -> str | None:
    """Return a human-readable problem with ``value`` or ``None`` if it is fine."""
    value = (value or "").strip()
    if not value:
        return "Add an HTTPS link."
    if len(value) > MAX_URL_LENGTH:
        return f"Links can be at most {MAX_URL_LENGTH} characters."
    parts = urlsplit(value)
    if parts.scheme.lower() != "https":
        return "Use a link that starts with https://"
    if parts.username or parts.password:
        return "Remove credentials from the link."
    try:
        _url_validator(value)
    except ValidationError:
        return "Enter a valid HTTPS link, for example https://example.org/data.csv"
    return None


def validate_https_url(value: str) -> None:
    """Django field validator: blank is allowed, anything else must be HTTPS."""
    if value and (error := https_url_error(value)):
        raise ValidationError(error)


_UNSAFE_FILENAME_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')


def sanitize_filename(name: str) -> str:
    """Reduce an uploaded filename to a safe display name (never used as a path)."""
    name = unicodedata.normalize("NFC", name or "")
    # Drop any directory components a browser or client may have sent.
    name = PureWindowsPath(PurePosixPath(name).name).name
    name = _UNSAFE_FILENAME_CHARS.sub("_", name).strip().strip(".")
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 170 - len(ext)] + dot + ext) if dot and len(ext) <= 10 else name[:180]
    return name


def file_extension(name: str) -> str:
    _, dot, ext = (name or "").rpartition(".")
    return ext.lower() if dot else ""


def upload_name_error(name: str) -> str | None:
    """Check a sanitized filename against the configured format policy."""
    if not name:
        return "The file needs a name."
    ext = file_extension(name)
    if not ext:
        return "Add a file extension such as .csv or .py so readers know the format."
    if ext not in settings.PROOF_ALLOWED_UPLOAD_EXTENSIONS:
        return f"“.{ext}” files are not accepted for upload here. Use an HTTPS link to the file instead."
    return None
