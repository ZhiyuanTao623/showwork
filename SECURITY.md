# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private vulnerability reporting for this repository instead: *Security → Report a vulnerability*. Include:

- what an attacker could do, and what they need to have (an account, staff rights, a crafted file…),
- steps to reproduce, and
- the version or commit you tested.

We aim to acknowledge reports within a few days and will credit you in the release notes unless you would rather stay anonymous.

## Scope

In scope: the application code in this repository, including authorization, upload and download handling, CSRF, XSS, data exposure through drafts, hidden or withdrawn content, notifications or metadata, and the default deployment configuration.

Out of scope: vulnerabilities in third-party dependencies that are already public (please still tell us if we need to upgrade), denial of service through traffic volume, and problems that require a misconfigured deployment, such as running with `PROOF_MODE=development` in public.

## Operating a deployment safely

- Run with `PROOF_MODE=production`, a strong `PROOF_SECRET_KEY` and HTTPS. See [docs/deployment.md](docs/deployment.md).
- Keep `PROOF_MEDIA_ROOT` off any publicly served path.
- Keep dependencies up to date. They are pinned in `requirements.txt`.
