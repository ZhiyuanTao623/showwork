"""Small fixed-window rate limiter backed by Django's cache.

Use a shared cache (the database cache in production) so limits apply across
worker processes.
"""

from __future__ import annotations

from django.conf import settings
from django.core.cache import cache


def client_ip(request) -> str:
    if settings.PROOF_TRUST_X_FORWARDED_FOR:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def user_key(request) -> str:
    if request.user.is_authenticated:
        return f"u{request.user.pk}"
    return f"ip{client_ip(request)}"


def allow(scope: str, key: str) -> bool:
    """Record one hit for ``scope``/``key``; return False once over the limit."""
    if not settings.PROOF_RATELIMIT_ENABLED:
        return True
    limit, window = settings.PROOF_RATE_LIMITS[scope]
    cache_key = f"proof-rl:{scope}:{key}"
    cache.add(cache_key, 0, timeout=window)
    try:
        count = cache.incr(cache_key)
    except ValueError:  # expired between add() and incr()
        cache.set(cache_key, 1, timeout=window)
        count = 1
    return count <= limit
