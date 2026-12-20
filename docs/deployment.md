# Deploying ShowWork

ShowWork is a single Django application. A deployment needs four things:

1. A server process: gunicorn, running in the provided Docker image.
2. A durable database: PostgreSQL in production.
3. Persistent, private file storage for uploads: a mounted volume.
4. HTTPS in front of it: Caddy in the example, or any reverse proxy.

GitHub can host the source, but a static host such as GitHub Pages cannot run the application.

## 1. Single server with Docker Compose (recommended)

You need a Linux server with Docker Engine and the Compose plugin, and a DNS `A`/`AAAA` record pointing your domain at it. Ports 80 and 443 must be open.

```bash
git clone https://github.com/ZhiyuanTao623/showwork.git && cd showwork
cp .env.example .env
```

Edit `.env`:

| Setting | Example | Notes |
|---|---|---|
| `PROOF_SECRET_KEY` | output of `python -c "import secrets; print(secrets.token_urlsafe(50))"` | Keep it secret. Changing it signs everyone out. |
| `PROOF_ALLOWED_HOSTS` | `proof.example.org` | Host names the site answers to. |
| `PROOF_CSRF_TRUSTED_ORIGINS` | `https://proof.example.org` | Needed because TLS ends at the proxy. |
| `PROOF_PUBLIC_ORIGIN` | `https://proof.example.org` | Used in share links and metadata. |
| `PROOF_DOMAIN` | `proof.example.org` | Read by Caddy to obtain a certificate. |
| `POSTGRES_PASSWORD` | long random string | Letters, digits, `-` and `_` only, because it is embedded in the database URL. |
| `PROOF_TRUST_X_FORWARDED_FOR` | `true` | Only behind your own proxy. Enables accurate per-IP throttling. |

Start everything:

```bash
docker compose --profile https up -d --build
docker compose ps                      # web should become "healthy"
docker compose exec web python manage.py createsuperuser
```

Visit `https://<your domain>`. The container runs `migrate` and `createcachetable` on every start; both are idempotent.

Compose pins `PROOF_MODE=production` for the `web` service, so a `.env` copied from development cannot switch on `DEBUG`.

### Trying the production image without a domain

Add these lines to `.env`, run `docker compose up -d --build` without the `https` profile, and open <http://127.0.0.1:8000>:

```
PROOF_ALLOWED_HOSTS=localhost,127.0.0.1
PROOF_SECURE_SSL_REDIRECT=false
PROOF_SECURE_COOKIES=false
```

Never use these settings on a public server.

## 2. HTTPS and proxies

- The example `deploy/Caddyfile` gets certificates automatically and forwards `X-Forwarded-Proto`.
- In production mode, Django trusts `X-Forwarded-Proto` for HTTPS detection (`PROOF_BEHIND_PROXY=true`). Only expose gunicorn through a proxy you control. Compose binds port 8000 to `127.0.0.1` for this reason.
- Set the proxy's request-body limit slightly above `PROOF_MAX_UPLOAD_BYTES`. The Caddyfile allows 60 MB for the default 50 MiB. In nginx this is `client_max_body_size 60m;`.
- Once HTTPS works for every visitor, enable HSTS with `PROOF_HSTS_SECONDS=31536000`. `PROOF_HSTS_INCLUDE_SUBDOMAINS` and `PROOF_HSTS_PRELOAD` are separate, site-wide decisions. Django's `check --deploy` reports them as warnings until you opt in.

## 3. Database migrations

Migrations run automatically when the container starts. To run them yourself, for example in a release step, set `PROOF_SKIP_MIGRATE=1` and run:

```bash
docker compose run --rm web python manage.py migrate
```

To check for model changes that have no migration (CI does this too):

```bash
python manage.py makemigrations --check --dry-run
```

## 4. Backups

All state lives in two places, and you must back up both together:

1. **The PostgreSQL database**: accounts, discoveries, versions, discussion and the audit log.
2. **The `media` volume**: the uploaded files. They are stored under random keys and only the database knows their names.

```bash
# Database (consistent online dump)
docker compose exec -T db pg_dump -U proof -Fc proof > backup-$(date +%F).dump

# Uploaded files
docker run --rm -v proof_media:/data/media -v "$PWD":/backup alpine \
  tar czf /backup/media-$(date +%F).tar.gz -C /data media
```

The volume name is `<project>_media`. Run `docker volume ls` to see it.

Copy backups off the server. A backup you have never restored is untested.

## 5. Restore check

Restore into a scratch environment regularly to prove the backups work:

```bash
# Fresh database volume, then load the dump
docker compose up -d db
docker compose exec -T db pg_restore -U proof -d proof --clean --if-exists < backup-YYYY-MM-DD.dump

# Restore files into the media volume
docker run --rm -v proof_media:/data/media -v "$PWD":/backup alpine \
  sh -c "cd /data && tar xzf /backup/media-YYYY-MM-DD.tar.gz"

docker compose up -d web
```

Then check that:

- `docker compose exec web python manage.py check` passes, and `/healthz` returns `{"status": "ok"}`.
- A known discovery page loads and its **Download** buttons return files whose SHA-256 matches the checksum shown on the page: `sha256sum <file>`.
- Your administrator account can sign in and open `/staff/`.

## 6. Administrators and moderation

- Create staff with `python manage.py createsuperuser`, or tick *Staff status* for a user in the admin.
- The moderation queue is at `/staff/`. Hide, restore and resolve actions all need a reason and are recorded in the append-only audit log. The admin shows the log read-only.
- Hidden content disappears from Explore, search, profiles, downloads and notification snippets. The author and staff can still open it.
- Withdrawal is an author action. It leaves a minimal notice at every version link and blocks platform downloads. It cannot recall copies already downloaded or files hosted elsewhere.

## 7. Upgrades

```bash
git pull
docker compose build web
docker compose up -d web       # migrations run on start
```

Back up before upgrading. Dependencies are pinned in `requirements.txt`, compiled from `requirements.in` with `uv pip compile`. Base images use major-version tags; pin image digests if you need fully reproducible builds.

## 8. Running without Docker

On any host with Python 3.12+ and PostgreSQL:

```bash
python -m venv /srv/proof/venv && . /srv/proof/venv/bin/activate
pip install -r requirements.txt
export PROOF_MODE=production PROOF_SECRET_KEY=... PROOF_ALLOWED_HOSTS=proof.example.org \
       DATABASE_URL=postgres://proof:...@localhost:5432/proof PROOF_MEDIA_ROOT=/srv/proof/media
python manage.py collectstatic --noinput
python manage.py migrate
python manage.py createcachetable
gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3 --worker-class gthread --threads 4 --timeout 120
```

Run gunicorn under a process supervisor such as systemd, behind nginx or Caddy with TLS. Make sure `PROOF_MEDIA_ROOT` is on persistent storage, is not served by the web server, and is included in backups.

## 9. Monitoring

- `GET /healthz` returns `200 {"status": "ok"}` when the database answers. The Docker `HEALTHCHECK` uses it.
- Logs go to stdout and stderr (`docker compose logs -f web`). Server errors are logged with tracebacks. Set `PROOF_LOG_LEVEL` to change verbosity.
