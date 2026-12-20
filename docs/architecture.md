# Architecture

ShowWork is a Django monolith with server-rendered templates and two small, optional scripts. Every page works without JavaScript; the scripts add autosave, upload progress and copy-to-clipboard.

## Apps

| App | Responsibility |
|---|---|
| `config` | Settings from environment variables, URL routing, security headers, rate limiting, test runner |
| `accounts` | `User` model, where `username` is the public, permanent handle. Sign-up, sign-in, dashboard and profiles |
| `research` | Discoveries, drafts, versions, stored files and materials. Contains the publication service, the weights policy, validation, previews, the composer and the download views |
| `discussion` | Threads and replies attached to a specific version, plus notifications |
| `moderation` | Reports, the staff queue and the append-only `ModerationEvent` audit log |
| `synthetic_example` | Optional and isolated: the seed command and a schema-specific viewer. Only installed when `PROOF_EXAMPLE_ENABLED=true` |

## Domain model

```
User ─┬─< Draft ──< Material >── StoredFile (immutable bytes, random key, sha256)
      │     │                        ▲
      │     └─ (revision of) ─┐      │ shared by reference, never copied
      └─< Discovery ──< Version ──< Material
             │  current_version ─┘      │
             │                          └─< Thread ──< Reply
             └─< Report / ModerationEvent    │
                                             └─< Notification
```

- A **Discovery** is the stable public identity: a random `public_id` that does not depend on the insight text, plus a pointer to the current version, its status (published or withdrawn) and moderation visibility.
- A **Version** is an immutable snapshot with a sequential `number`, unique per discovery. Its text fields come from the shared `ResearchContent` abstract model.
- A **Draft** is private and editable, and has a `revision` counter for optimistic concurrency. A draft for a revision points at the discovery and the `source_version` it started from.
- A **Material** belongs to exactly one draft or one version, enforced by a check constraint. It has either a stored file or an HTTPS URL, also enforced by a check constraint. Its role is data, code, weights or extra, and extras also have a kind.
- A **StoredFile** is written once under a random key and never modified. Replacing a file in a draft creates a new StoredFile, so older versions keep serving their original bytes.

## Key flows

**Saving a draft** (`services.save_draft`). The client sends the revision it loaded, and the update is a compare-and-set: `UPDATE … WHERE revision = expected`. A stale tab or device gets `409 Conflict` and nothing is overwritten. Material edits are applied only to materials that belong to that draft, so IDs from someone else's draft are ignored.

**Uploading** (`services.store_upload`). `SizeLimitUploadHandler` drops oversized files while the request is still streaming. The filename is sanitized, the extension is checked against the configured policy and the per-account quota is enforced. The bytes are then hashed and saved. Any failure marks the record `failed`, removes partial bytes and is never shown as ready.

**Publishing** (`services.publish_draft`) runs in one transaction:

1. Claim the draft with a compare-and-set from `editing` to `published`, guarded by the expected revision. A duplicate request (double click or retry) finds the draft already published and returns the same version, so no second version is created.
2. Re-validate on the server with `validate_draft`. Any issue rolls the whole transaction back and leaves the draft untouched.
3. For a revision, lock the discovery and require `current_version == source_version`. Otherwise the request is rejected as stale. The unique `(discovery, number)` constraint is a second safeguard.
4. Copy the content into a new `Version`, prune weights fields that don't apply to the chosen policy, and copy the material rows, which reference the same StoredFiles. Then move `current_version`.

On SQLite, `transaction_mode=IMMEDIATE` serializes writers. On PostgreSQL, row locks and the conditional `UPDATE` give the same guarantees.

**File clean-up** (`services.cleanup_files`) deletes a StoredFile only when no material in any draft or version references it.

**Visibility** (`Discovery.can_view_content`) is the single check used by detail pages, downloads, discussion and notifications:

| State | Who can see content and download files |
|---|---|
| Public | everyone |
| Hidden by staff | the author and staff |
| Withdrawn | staff only (the public sees a minimal notice) |

Explore, search and profiles use `Discovery.objects.public()`.

## The weights policy

`research/weights.py::validate_weights` is the single validation function for all four policies. Its unit tests cover every branch. `prune_irrelevant` removes fields that don't apply before a version is stored. Declarations are author-supplied, and the platform never presents them as verified.

## Extension points

- **Viewers** (`research/viewers.py`). An installed app can register a read-only viewer for an exact file schema. Viewer errors are caught and logged, and the generic download always stays. The synthetic example is the reference implementation.
- **Upload policy**: `PROOF_ALLOWED_UPLOAD_EXTENSIONS`, `PROOF_MAX_UPLOAD_BYTES` and `PROOF_ACCOUNT_QUOTA_BYTES`.
- **Branding**: `PROOF_SITE_NAME` and `PROOF_TAGLINE`. Templates and CSS tokens live in `templates/` and `static/css/proof.css`, with light and dark themes.
- **Storage** goes through Django's `storages["private"]`. The default is the filesystem. An S3-compatible backend would only need a different `STORAGES` entry, but downloads must stay behind the permission-checked view.

## Security model

- Session authentication with CSRF protection on every state change. Ownership is always checked on the server. Private resources return 404 to other signed-in users, and anonymous visitors are sent to sign in.
- All user content is plain text: templates escape it, and links become `rel="nofollow ugc"` anchors.
- The Content Security Policy is strict (`script-src 'self'`, with no inline scripts or styles), plus `X-Frame-Options: DENY`, `nosniff` and `Referrer-Policy: same-origin`.
- Downloads are sent as `application/octet-stream` attachments with `Content-Security-Policy: sandbox` and a `Repr-Digest` header.
- Signups, logins, comments, uploads and reports are rate limited.

## Tests

See the README. In short, `tests/` drives the application through HTTP and real browsers with independent sessions. App-level `tests/` packages cover units. The suite never depends on the example app.
