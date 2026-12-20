# Contributing to ShowWork

Thanks for helping. ShowWork aims to stay small and dependable: one Django app with server-rendered pages, minimal JavaScript, and honest behaviour such as no fake activity, no simulated success and no "verified" badges for filling in a form.

## Set up

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m playwright install chromium
python manage.py migrate
python manage.py runserver
```

## Before opening a pull request

```bash
ruff check . && ruff format --check .
python manage.py makemigrations --check --dry-run
python manage.py test
```

CI runs the same checks on SQLite and PostgreSQL, plus a Docker build. It needs no secrets.

## Guidelines

- **Put rules in the service layer.** Publishing, saving, uploads and moderation go through `research/services.py`, `discussion/services.py` and `moderation/services.py`. Views stay thin.
- **Test behaviour through HTTP.** Prefer tests that act like users, with separate `Client` sessions or browser contexts, over tests that poke the ORM. Permission changes need a test that makes the forbidden request directly.
- **Keep the platform generic.** Never hardcode research examples, metrics or featured content. Schema-specific views belong in an optional app that registers a viewer (see `research/viewers.py`).
- **Treat user content as plain text.** Do not render uploaded HTML, run notebooks, unpack archives, load model weights or fetch user-supplied URLs on the server.
- **Keep the CSP strict.** Add no inline `<script>` or `style=""`; put styles in `static/css/proof.css` and behaviour in `static/js/`.
- **Pages must work without JavaScript, stay accessible and fit narrow screens.** That means labels for every control, visible focus and no horizontal overflow at 390 px.
- **Change dependencies deliberately.** Edit `requirements.in` or `requirements-dev.in`, then run `uv pip compile` to update the pinned `.txt` files.

## Reporting bugs and proposing features

Open an issue using the templates. For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

By participating you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
