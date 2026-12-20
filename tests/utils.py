"""Helpers that drive the application through real HTTP requests.

Tests act like browsers: separate ``Client`` instances are separate sessions,
and everything goes through URLs, forms and uploads rather than the ORM.
"""

from __future__ import annotations

import re

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from research.models import Discovery, Draft, Material

PASSWORD = "a-long-test-passphrase-42"
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


class Browser:
    """One independent session (like one browser profile)."""

    def __init__(self, handle: str | None = None):
        self.client = Client()
        self.handle = handle

    # -- accounts --------------------------------------------------------

    def signup(self, handle: str, display_name: str = "", next_url: str = ""):
        self.handle = handle
        data = {
            "username": handle,
            "display_name": display_name,
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        if next_url:
            data["next"] = next_url
        return self.client.post(reverse("accounts:signup"), data)

    def login(self, handle: str | None = None):
        handle = handle or self.handle
        return self.client.post(reverse("accounts:login"), {"username": handle, "password": PASSWORD})

    def logout(self):
        return self.client.post(reverse("accounts:logout"))

    # -- drafts ------------------------------------------------------------

    def new_draft(self) -> Draft:
        response = self.client.get(reverse("research:new"))
        assert response.status_code == 302, response.status_code
        draft_id = re.search(UUID_RE, response["Location"]).group(0)
        return Draft.objects.get(pk=draft_id)

    def save(self, draft: Draft, data: dict, *, action: str = "save", revision: int | None = None, ajax=True):
        draft.refresh_from_db()
        payload = {"revision": draft.revision if revision is None else revision, "action": action, **data}
        headers = {"HTTP_X_REQUESTED_WITH": "fetch"} if ajax else {}
        return self.client.post(reverse("research:draft", args=[draft.pk]), payload, **headers)

    def add_material(self, draft: Draft, role: str, source: str = "file") -> Material:
        before = set(draft.materials.values_list("pk", flat=True))
        response = self.save(draft, {}, action=f"add:{role}:{source}")
        assert response.status_code == 200, response.content
        return draft.materials.exclude(pk__in=before).get()

    def material(self, draft: Draft, role: str, index: int = 0) -> Material:
        return list(draft.materials.filter(role=role).order_by("position", "id"))[index]

    def upload(self, draft: Draft, material: Material, name: str, content: bytes):
        return self.client.post(
            reverse("research:material_upload", args=[draft.pk, material.pk]),
            {"file": SimpleUploadedFile(name, content)},
            HTTP_X_REQUESTED_WITH="fetch",
        )

    def publish(self, draft: Draft, *, confirm: bool = True, change_note: str | None = None, revision=None):
        draft.refresh_from_db()
        data = {"revision": draft.revision if revision is None else revision}
        if confirm:
            data["confirm"] = "on"
        if change_note is not None:
            data["change_note"] = change_note
        return self.client.post(reverse("research:draft_publish", args=[draft.pk]), data)

    # -- composite flows ------------------------------------------------

    def draft_ready_to_publish(
        self,
        insight: str,
        *,
        data_name: str = "observations.csv",
        data_bytes: bytes = b"run,value\n1,0.5\n2,0.7\n",
        code_url: str = "https://example.org/lab/repo",
        code_revision: str = "a1b2c3d",
        weights: dict | None = None,
        extra: dict | None = None,
    ) -> Draft:
        draft = self.new_draft()
        data_material = self.material(draft, "data")
        code_material = self.material(draft, "code")
        response = self.upload(draft, data_material, data_name, data_bytes)
        assert response.status_code == 200, response.content
        fields = {
            "insight": insight,
            "conditions": "Single workstation, three repeated runs.",
            "verification": "Open the CSV and compare the value column across runs.",
            f"m-{code_material.pk}-source": "link",
            f"m-{code_material.pk}-url": code_url,
            f"m-{code_material.pk}-revision": code_revision,
            f"m-{code_material.pk}-label": "Analysis code",
            f"m-{data_material.pk}-source": "file",
            f"m-{data_material.pk}-label": "Raw observations",
            **(weights or {"weights_policy": "none", "weights_none_reason": "Plain measurement, no model."}),
            **(extra or {}),
        }
        response = self.save(draft, fields)
        assert response.status_code == 200, response.content
        return draft

    def publish_new(self, insight: str, **kwargs) -> Discovery:
        draft = self.draft_ready_to_publish(insight, **kwargs)
        response = self.publish(draft)
        assert response.status_code == 302, response.content.decode()[:2000]
        draft.refresh_from_db()
        return draft.published_version.discovery


class ProofTestCase(TestCase):
    def browser(self, handle: str, display_name: str = "") -> Browser:
        browser = Browser()
        response = browser.signup(handle, display_name)
        self.assertEqual(response.status_code, 302, response.content.decode()[:1500])
        return browser

    def download(self, client: Client, url: str) -> bytes:
        response = client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return b"".join(response.streaming_content)
