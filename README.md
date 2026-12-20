# ShowWork

**Show your work. Let others check it.**

ShowWork is a small, self-hostable web platform for publishing research *discoveries*: a single finding backed by its raw data and code, with no paper required. Anyone can read a discovery and download its evidence without an account. Signed-in readers can ask questions, challenge the result or report a replication, and the author can reply and publish a revision. There is no accept/reject gate and no "verified" badge.

Live at **[showwork.dev](https://showwork.dev)**. The site name and tagline are configurable, so you can run your own instance under any name. Environment variables keep the `PROOF_` prefix from the project's working name.

![A published discovery: the finding as the headline, evidence with downloads and checksums, conditions, and how to check it](docs/screenshots/discovery-paper-free.png)

## What it does

- **Publish without a paper.** The required parts are a one-sentence insight (up to 300 characters), at least one data file or HTTPS link, an explicit choice about model weights, and two short fields: *Under what conditions?* and *How can someone check this?* Code is optional but recommended; without it the page shows "No code shared". A title, abstract, paper, slides, video and anything else are optional, and leaving them out never lowers visibility.
- **Real evidence.** Uploads are stored unchanged, outside any public directory, with their size and SHA-256 checksum. They are always served as downloads and are never executed or rendered. CSV/TSV files get a small, bounded preview. Uploaded files and external links are labeled differently, because links can change.
- **Model weights, stated explicitly.** Authors choose one of four options: *new or fine-tuned* (checkpoint or pinned link), *existing public model* (ID, revision and link), *closed or restricted* (shown as "Weights restricted"), or *no model involved*.
- **Private drafts that save on the server.** Drafts autosave, show live upload progress with retry, can be resumed on another device, and include a live preview built from the same template readers see. Edits from a stale tab or device are rejected rather than silently overwriting newer work.
- **Immutable versions.** `/d/<id>/` always shows the latest version and `/d/<id>/v/<n>/` always shows that exact snapshot, with its original files and its own discussion. A revision requires a change note.
- **Discussion and notifications.** Questions, comments, challenges and self-reported replication reports, either on the whole discovery or on a specific artifact. Replies show an *Author* badge derived from ownership. Notifications are deduplicated and link to the exact version and thread.
- **Moderation.** Users can report discoveries or comments, and staff can hide, restore or resolve them from a queue. Every action needs a reason and goes into an audit log. Authors can withdraw a discovery, which leaves a minimal public notice and blocks downloads.
- **Explore.** A newest-first feed with search across insights, titles, tags and handles, plus tag filters and pagination. It starts honestly empty, with no seeded content or fake activity.

| Feed | Composer | Discussion | Mobile |
|---|---|---|---|
| ![Feed](docs/screenshots/feed.png) | ![Composer](docs/screenshots/composer.png) | ![Discussion](docs/screenshots/discussion.png) | ![Mobile](docs/screenshots/discovery-mobile.png) |

## Quick start (local development)

Requirements: Python 3.12–3.14. No Docker, database server, cloud account or API key is needed.

```bash
git clone https://github.com/ZhiyuanTao623/showwork.git
cd showwork
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000>. The site starts empty. Create an account and select **Publish a discovery**.

Local data lives in `var/`: the SQLite database is `var/proof.sqlite3` and private uploads are in `var/media/`. Both are git-ignored. To start over, delete `var/` and run `migrate` again.

### Create an administrator

```bash
python manage.py createsuperuser
```

Staff accounts can use the moderation queue at `/staff/` and the Django admin at `/admin/`. You can move the admin path with `PROOF_ADMIN_PATH`.

## Running the tests

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium     # browser for the end-to-end test
python manage.py test                     # full suite
python manage.py test --exclude-tag browser   # everything except the browser test
```

The suite always starts from an empty, isolated test database with uploads in a temporary directory. The optional example is not installed. It covers:

- **`tests/test_acceptance.py`**: the acceptance scenarios over HTTP with independent sessions. These include private drafts, publishing without a paper, search, byte-for-byte downloads, duplicate-publish protection, questions, notifications and replies, ID-tampering attempts, v1/v2 integrity, every weights branch, invalid URLs, size and quota limits, failed-upload retry, duplicate handles, concurrent edits, cross-version references, reports, hiding and restoring, withdrawal, and script injection.
- **`tests/test_restart.py`**: starts the app as a separate process, publishes and comments through plain HTML forms, restarts the process on the same database and media directory, and checks that everything persisted.
- **`tests/test_browser.py`**: two isolated Playwright browser contexts (Alice and Bob) run the full release scenario. They also check keyboard focus, label coverage, and horizontal overflow at 390 px and 1440 px.
- **Unit tests** for the weights policy (all branches), validators and previews.

If Playwright's bundled Chromium is unavailable, the browser test falls back to an installed Chrome or Edge. You can force a channel with `PROOF_BROWSER_CHANNEL=chrome`. To save screenshots, set `PROOF_SCREENSHOT_DIR`:

```bash
PROOF_SCREENSHOT_DIR=docs/screenshots python manage.py test tests.test_browser
```

Linting: `ruff check . && ruff format --check .`

## Optional: synthetic example (development only)

The platform never needs example content. To see a filled-in discovery locally:

```bash
PROOF_EXAMPLE_ENABLED=true python manage.py seed_example
PROOF_EXAMPLE_ENABLED=true python manage.py runserver
```

On Windows PowerShell, first run `$env:PROOF_EXAMPLE_ENABLED="true"`.

The command is idempotent and publishes through the same service real users use. It refuses to run in production mode. Every account, text and comment it creates is labeled **Synthetic example**. The example is 100 generated retrieval outcomes with a small analysis script, and no trained models are involved. With the example app enabled, an opt-in viewer for exactly that CSV schema toggles between per-query and equal-group Recall@1. Every other file uses the generic evidence view.

## Configuration

All configuration is through environment variables. A local `.env` file is also read, and real environment variables take precedence. `.env.example` documents every setting.

| Variable | Default | Purpose |
|---|---|---|
| `PROOF_MODE` | `development` (`production` in Docker) | Selects safe defaults; see below |
| `PROOF_SECRET_KEY` | dev-only fallback | **Required in production** |
| `PROOF_ALLOWED_HOSTS` | localhost names | **Required in production**, comma-separated |
| `PROOF_CSRF_TRUSTED_ORIGINS` | empty | e.g. `https://proof.example.org` |
| `PROOF_PUBLIC_ORIGIN` | request host | Origin used in share links |
| `DATABASE_URL` | `sqlite:///var/proof.sqlite3` | e.g. `postgres://user:pass@host:5432/proof` |
| `PROOF_MEDIA_ROOT` | `var/media` | Private upload storage; must be persistent |
| `PROOF_SITE_NAME`, `PROOF_TAGLINE` | ShowWork, … | Branding |
| `PROOF_MAX_UPLOAD_BYTES` | 52428800 (50 MiB) | Per-file upload limit |
| `PROOF_ACCOUNT_QUOTA_BYTES` | 1073741824 (1 GiB) | Per-account storage quota |
| `PROOF_ALLOWED_UPLOAD_EXTENSIONS` / `PROOF_EXTRA_UPLOAD_EXTENSIONS` | common formats | Replace or extend the accepted file types |
| `PROOF_RATELIMIT_*` | e.g. `SIGNUP=10/3600` | Throttling for signups, logins, comments, uploads, reports |
| `PROOF_EXAMPLE_ENABLED` | `false` | Installs the optional synthetic example app |

### Upload limits and formats

- Each file can be up to 50 MiB, and each account has a 1 GiB quota. Both are configurable.
- Accepted extensions cover common data, code, checkpoint and supporting formats, for example `csv parquet json h5 npz zip py ipynb r safetensors pt onnx gguf pdf png mp4 pptx`. The full list is in `config/settings.py`.
- For anything larger or in another format, authors add an HTTPS link instead, ideally to a data repository or model registry, with a pinned revision.
- Size, extension and filename are validated on the server. Files are stored under random keys, served only through permission-checked download URLs, and always sent as `application/octet-stream` attachments with `nosniff` and a sandboxing CSP. Archives are never unpacked, models never loaded, notebooks never run, uploaded HTML never rendered, and external links never fetched.

### Development vs production mode

| | `development` | `production` |
|---|---|---|
| `DEBUG` | on | off |
| Secret key / allowed hosts | fallbacks | must be set, or startup fails |
| Database | SQLite in `var/` | PostgreSQL recommended (`DATABASE_URL`) |
| Static files | served by `runserver` | hashed, compressed and served by WhiteNoise |
| Cookies / HTTPS | plain HTTP | secure cookies, HTTPS redirect, proxy-aware |
| Throttling cache | in-memory | database cache shared by workers |

## Deploying

The application needs a server process, a durable database and persistent file storage. **A static host such as GitHub Pages cannot run it.** The repository includes a production `Dockerfile` and an example `compose.yaml` for one server, with PostgreSQL, a persistent media volume, and optional automatic HTTPS through Caddy:

```bash
cp .env.example .env    # set PROOF_SECRET_KEY, PROOF_ALLOWED_HOSTS, PROOF_CSRF_TRUSTED_ORIGINS,
                        # PROOF_PUBLIC_ORIGIN, POSTGRES_PASSWORD and PROOF_DOMAIN
docker compose --profile https up -d --build
docker compose exec web python manage.py createsuperuser
```

See **[docs/deployment.md](docs/deployment.md)** for HTTPS, allowed hosts, migrations, backups, restore checks, upgrades and running without Docker.

## Project layout

```
config/            settings (env-driven), URLs, security middleware, rate limiter, test runner
accounts/          user model (handle = username), sign-up/in, dashboard, public profiles
research/          discoveries, drafts, versions, files, materials; publication service,
                   weights policy, validation, previews, composer and download views
discussion/        threads, replies, notifications
moderation/        reports, audit log, staff queue
synthetic_example/ optional, isolated example (not installed by default)
templates/ static/ server-rendered UI, one stylesheet, two small scripts
tests/             acceptance, restart and browser tests
docs/              deployment and architecture guides, screenshots
```

Read **[docs/architecture.md](docs/architecture.md)** for the domain model, the publication transaction and the extension points.

## Contributing and security

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability, follow [SECURITY.md](SECURITY.md) and do not open a public issue.

## License

[MIT](LICENSE). Icon shapes are adapted from [Lucide](https://lucide.dev) (ISC); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
