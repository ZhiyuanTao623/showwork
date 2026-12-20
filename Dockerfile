# Production image for ShowWork: Django + gunicorn, static files served by WhiteNoise.
# Uploaded research files live in /data/media (mount a persistent volume there).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PROOF_MODE=production \
    PROOF_MEDIA_ROOT=/data/media \
    PROOF_STATIC_ROOT=/app/staticfiles \
    PROOF_VAR_DIR=/data/var

WORKDIR /app

RUN groupadd --system proof && useradd --system --gid proof --home-dir /app --shell /usr/sbin/nologin proof

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY . .

# collectstatic needs settings to load; these build-time values are never used at runtime.
RUN PROOF_SECRET_KEY=collectstatic-only PROOF_ALLOWED_HOSTS=localhost PROOF_CACHE=locmem \
    python manage.py collectstatic --noinput \
 && chmod -R a+rX /app/staticfiles \
 && mkdir -p /data/media /data/var \
 && chown -R proof:proof /data \
 && chmod +x docker/entrypoint.sh
# Static files stay owned by root: readable by the app user, never writable.

USER proof
EXPOSE 8000
VOLUME ["/data/media"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "docker/healthcheck.py"]

ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--worker-class", "gthread", \
     "--threads", "4", \
     "--timeout", "120", \
     "--no-control-socket", \
     "--access-logfile", "-"]
