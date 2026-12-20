"""
Django settings for ShowWork.

Every deployment-specific value comes from environment variables (optionally
loaded from a local ``.env`` file). See ``.env.example`` for the full list.

Two modes exist:

* ``PROOF_MODE=development`` (default when unset, e.g. ``manage.py runserver``):
  DEBUG on, SQLite in ``var/``, an insecure fallback secret key.
* ``PROOF_MODE=production`` (the default inside the Docker image): DEBUG off,
  a real secret key and allowed hosts are mandatory, secure cookies, HTTPS.
"""

from __future__ import annotations

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal ``.env`` loader: KEY=VALUE lines, ``#`` comments, no expansion.

    Real environment variables always win over the file.
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer, got {value!r}") from exc


def env_list(name: str, default: list[str]) -> list[str]:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Mode, identity and core security
# ---------------------------------------------------------------------------

PROOF_MODE = (env("PROOF_MODE", "development") or "development").lower()
if PROOF_MODE not in {"development", "production"}:
    raise ImproperlyConfigured("PROOF_MODE must be 'development' or 'production'.")
PRODUCTION = PROOF_MODE == "production"

DEBUG = env_bool("PROOF_DEBUG", not PRODUCTION)

SECRET_KEY = env("PROOF_SECRET_KEY")
if not SECRET_KEY:
    if PRODUCTION:
        raise ImproperlyConfigured(
            "PROOF_SECRET_KEY must be set in production mode. Generate one with:\n"
            '  python -c "import secrets; print(secrets.token_urlsafe(50))"'
        )
    SECRET_KEY = "dev-insecure-key-do-not-use-in-production-0123456789abcdef"

ALLOWED_HOSTS = env_list(
    "PROOF_ALLOWED_HOSTS",
    [] if PRODUCTION else ["localhost", "127.0.0.1", "[::1]", "testserver"],
)
if PRODUCTION and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("PROOF_ALLOWED_HOSTS must list your domain(s) in production mode.")

CSRF_TRUSTED_ORIGINS = env_list("PROOF_CSRF_TRUSTED_ORIGINS", [])

# Branding: change it without touching code. (Settings keep the PROOF_ prefix
# from the project's working name.)
PROOF_SITE_NAME = env("PROOF_SITE_NAME", "ShowWork")
PROOF_TAGLINE = env("PROOF_TAGLINE", "Show your work. Let others check it.")
# Absolute public origin, used for share links and metadata when set
# (e.g. https://proof.example.org). Falls back to the request host.
PROOF_PUBLIC_ORIGIN = (env("PROOF_PUBLIC_ORIGIN", "") or "").rstrip("/")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "research",
    "discussion",
    "moderation",
]

# The synthetic example (seed command + optional viewer) is isolated in its own
# app and only installed when explicitly enabled. The platform never needs it.
PROOF_EXAMPLE_ENABLED = env_bool("PROOF_EXAMPLE_ENABLED", False)
if PROOF_EXAMPLE_ENABLED:
    INSTALLED_APPS.append("synthetic_example")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "config.context_processors.site",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Data: database, private file storage, cache
# ---------------------------------------------------------------------------

VAR_DIR = Path(env("PROOF_VAR_DIR", str(BASE_DIR / "var")))

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", f"sqlite:///{(VAR_DIR / 'proof.sqlite3').as_posix()}"),
        conn_max_age=env_int("PROOF_DB_CONN_MAX_AGE", 60 if PRODUCTION else 0),
        conn_health_checks=True,
    )
}
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    # Make a fresh checkout runnable: create the directory for the SQLite file.
    _sqlite_name = str(DATABASES["default"].get("NAME") or "")
    if _sqlite_name and _sqlite_name != ":memory:":
        Path(_sqlite_name).parent.mkdir(parents=True, exist_ok=True)
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"]["OPTIONS"] = {
        # IMMEDIATE transactions serialize writers up front, which is what the
        # publish/revision compare-and-set logic relies on under SQLite.
        "transaction_mode": "IMMEDIATE",
        "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    }
    # A file-backed test database lets the live-server browser tests serve
    # concurrent requests safely. It is created and destroyed by the runner.
    DATABASES["default"]["TEST"] = {"NAME": str(VAR_DIR / "test-db.sqlite3")}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Uploaded research files live outside any publicly served directory. They are
# only reachable through visibility-checked download views.
PROOF_MEDIA_ROOT = Path(env("PROOF_MEDIA_ROOT", str(VAR_DIR / "media")))

STATIC_URL = "/static/"
STATIC_ROOT = Path(env("PROOF_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STATICFILES_DIRS = [BASE_DIR / "static"]

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(PROOF_MEDIA_ROOT), "base_url": "/no-public-media/"},
    },
    "private": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(PROOF_MEDIA_ROOT), "base_url": "/no-public-media/"},
    },
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if PRODUCTION
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}

_cache_backend = (env("PROOF_CACHE", "db" if PRODUCTION else "locmem") or "locmem").lower()
if _cache_backend == "db":
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "proof_cache",
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "research:explore"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": env_int("PROOF_PASSWORD_MIN_LENGTH", 10)},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "config.views.csrf_failure"

# ---------------------------------------------------------------------------
# Production hardening (all overridable)
# ---------------------------------------------------------------------------

_secure_cookies = env_bool("PROOF_SECURE_COOKIES", PRODUCTION)
SESSION_COOKIE_SECURE = _secure_cookies
CSRF_COOKIE_SECURE = _secure_cookies
SECURE_SSL_REDIRECT = env_bool("PROOF_SECURE_SSL_REDIRECT", PRODUCTION)
SECURE_HSTS_SECONDS = env_int("PROOF_HSTS_SECONDS", 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("PROOF_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = env_bool("PROOF_HSTS_PRELOAD", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if env_bool("PROOF_BEHIND_PROXY", PRODUCTION):
    # The reverse proxy (Caddy, nginx, a load balancer) terminates TLS and
    # sets X-Forwarded-Proto. Only enable this behind a proxy you control.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = env_bool("PROOF_USE_X_FORWARDED_HOST", False)

# Client IP used for throttling. Only trust X-Forwarded-For behind your proxy.
PROOF_TRUST_X_FORWARDED_FOR = env_bool("PROOF_TRUST_X_FORWARDED_FOR", False)

# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------

MIB = 1024 * 1024
PROOF_MAX_UPLOAD_BYTES = env_int("PROOF_MAX_UPLOAD_BYTES", 50 * MIB)
PROOF_ACCOUNT_QUOTA_BYTES = env_int("PROOF_ACCOUNT_QUOTA_BYTES", 1024 * MIB)
PROOF_MAX_MATERIALS_PER_DRAFT = env_int("PROOF_MAX_MATERIALS_PER_DRAFT", 40)

_DEFAULT_EXTENSIONS = [
    # tabular and structured data
    "csv",
    "tsv",
    "txt",
    "dat",
    "log",
    "json",
    "jsonl",
    "ndjson",
    "xml",
    "yaml",
    "yml",
    "toml",
    "parquet",
    "feather",
    "arrow",
    "avro",
    "orc",
    "xlsx",
    "xls",
    "ods",
    "h5",
    "hdf5",
    "nc",
    "npy",
    "npz",
    "mat",
    "sav",
    "dta",
    "rds",
    "rdata",
    "sqlite",
    "db",
    "fits",
    "fasta",
    "fa",
    "fastq",
    "vcf",
    "bed",
    "pdb",
    "cif",
    "edf",
    # archives
    "zip",
    "tar",
    "gz",
    "tgz",
    "bz2",
    "xz",
    "zst",
    "7z",
    # code
    "py",
    "ipynb",
    "r",
    "rmd",
    "qmd",
    "jl",
    "m",
    "c",
    "cc",
    "cpp",
    "h",
    "hpp",
    "cu",
    "java",
    "kt",
    "scala",
    "js",
    "ts",
    "go",
    "rs",
    "rb",
    "sh",
    "ps1",
    "sql",
    "swift",
    "lua",
    "pl",
    "hs",
    "ml",
    "f90",
    "do",
    "sas",
    "tex",
    "cfg",
    "ini",
    "lock",
    "patch",
    "diff",
    # model weights and checkpoints
    "pt",
    "pth",
    "bin",
    "safetensors",
    "ckpt",
    "onnx",
    "gguf",
    "ggml",
    "keras",
    "pb",
    "tflite",
    "pkl",
    "joblib",
    "msgpack",
    # papers, media and other supporting material
    "pdf",
    "md",
    "rst",
    "html",
    "htm",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "svg",
    "tif",
    "tiff",
    "mp4",
    "webm",
    "mov",
    "mp3",
    "wav",
    "ogg",
    "flac",
    "m4a",
    "pptx",
    "ppt",
    "key",
    "odp",
    "docx",
    "doc",
    "odt",
    "epub",
    "bib",
    "ris",
]
PROOF_ALLOWED_UPLOAD_EXTENSIONS = sorted(
    {
        ext.lower().lstrip(".")
        for ext in env_list("PROOF_ALLOWED_UPLOAD_EXTENSIONS", _DEFAULT_EXTENSIONS)
        + env_list("PROOF_EXTRA_UPLOAD_EXTENSIONS", [])
    }
)

# Bound non-file form data; files stream to temporary storage past 2.5 MiB.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * MIB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 4000
FILE_UPLOAD_MAX_MEMORY_SIZE = int(2.5 * MIB)
FILE_UPLOAD_HANDLERS = [
    "research.uploads.SizeLimitUploadHandler",
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750

# ---------------------------------------------------------------------------
# Throttling: "count/seconds" per scope. Set PROOF_RATELIMIT_ENABLED=false to
# turn it off entirely (not recommended in production).
# ---------------------------------------------------------------------------

PROOF_RATELIMIT_ENABLED = env_bool("PROOF_RATELIMIT_ENABLED", True)


def _rate(name: str, default: str) -> tuple[int, int]:
    raw = env(f"PROOF_RATELIMIT_{name.upper()}", default) or default
    count, _, seconds = raw.partition("/")
    try:
        return int(count), int(seconds)
    except ValueError as exc:
        raise ImproperlyConfigured(f"PROOF_RATELIMIT_{name.upper()} must look like '10/3600'") from exc


PROOF_RATE_LIMITS = {
    "signup": _rate("signup", "10/3600"),
    "login": _rate("login", "20/600"),
    "comment": _rate("comment", "30/600"),
    "upload": _rate("upload", "120/3600"),
    "report": _rate("report", "20/3600"),
}

# ---------------------------------------------------------------------------
# Internationalisation, admin, logging
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("PROOF_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

PROOF_ADMIN_PATH = (env("PROOF_ADMIN_PATH", "admin/") or "admin/").strip("/") + "/"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("PROOF_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}

TEST_RUNNER = "config.test_runner.ProofTestRunner"
