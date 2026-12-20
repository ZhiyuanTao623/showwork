"""Acceptance suite (spec section 5), driven through HTTP with independent sessions.

Runs against an empty, isolated test database with temporary uploads and with
no example content installed.
"""

from __future__ import annotations

import hashlib

from django.conf import settings
from django.test import Client, override_settings
from django.urls import reverse

from discussion.models import Notification, Reply, Thread
from moderation.models import ModerationEvent, Report
from research.models import Discovery, Draft, Material, StoredFile, Version
from tests.utils import Browser, ProofTestCase

ALICE_INSIGHT = "Salt-crystal growth rate doubles when the beaker sits on cork instead of steel."
ALICE_DATA = b"trial,surface,growth_mm_per_day\n1,cork,0.82\n2,steel,0.41\n3,cork,0.79\n4,steel,0.43\n"


class EmptyStartAndPrivateDraftsTest(ProofTestCase):
    """1. Start clean; drafts are private and recoverable."""

    def test_empty_platform_and_private_draft_recovery(self):
        self.assertFalse(settings.PROOF_EXAMPLE_ENABLED)
        self.assertNotIn("synthetic_example", settings.INSTALLED_APPS)
        self.assertEqual(Discovery.objects.count(), 0)

        anon = Client()
        page = anon.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "No discoveries yet")
        self.assertContains(page, "Publish a discovery")
        self.assertNotContains(page, 'class="entry"')

        alice = self.browser("alice", "Alice Example")
        bob = self.browser("bob")

        draft = alice.new_draft()
        data_material = alice.material(draft, "data")
        upload = alice.upload(draft, data_material, "partial.csv", b"a,b\n1,2\n")
        self.assertEqual(upload.status_code, 200)
        response = alice.save(draft, {"insight": "An incomplete thought about crystals", "conditions": ""})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

        alice.logout()
        self.assertEqual(alice.client.get(draft.get_absolute_url()).status_code, 302)  # needs sign-in
        alice.login()
        recovered = alice.client.get(draft.get_absolute_url())
        self.assertContains(recovered, "An incomplete thought about crystals")
        self.assertContains(recovered, "partial.csv")

        # A second device (new session) for Alice sees the same saved state.
        second_device = Browser("alice")
        second_device.login()
        self.assertContains(second_device.client.get(draft.get_absolute_url()), "partial.csv")

        file_url = reverse("research:draft_file", args=[draft.pk, data_material.pk])
        self.assertEqual(alice.client.get(file_url).status_code, 200)
        for client in (bob.client, anon):
            self.assertIn(client.get(draft.get_absolute_url()).status_code, (302, 404))
            self.assertIn(client.get(file_url).status_code, (302, 404))
            self.assertIn(client.get(reverse("research:draft_preview", args=[draft.pk])).status_code, (302, 404))
        self.assertEqual(bob.client.get(draft.get_absolute_url()).status_code, 404)
        self.assertEqual(bob.client.get(file_url).status_code, 404)

        # Drafts never leak into public listings.
        self.assertNotContains(anon.get("/?q=crystals"), "incomplete thought")
        self.assertNotContains(anon.get("/u/alice/"), "incomplete thought")


class PublishWithoutPaperTest(ProofTestCase):
    """2. Publish an arbitrary finding with data, code and weights; no paper."""

    def test_publish_and_read_anonymously(self):
        alice = self.browser("alice")
        draft = alice.draft_ready_to_publish(
            ALICE_INSIGHT,
            data_name="growth.csv",
            data_bytes=ALICE_DATA,
            extra={"tags_text": "Crystallography, kitchen science"},
        )
        review = alice.client.get(reverse("research:draft_publish", args=[draft.pk]))
        self.assertContains(review, ALICE_INSIGHT)
        self.assertContains(review, "I have the right to share this content")
        self.assertNotContains(review, "Before you can publish")

        draft.refresh_from_db()
        revision = draft.revision
        first = alice.publish(draft, revision=revision)
        self.assertEqual(first.status_code, 302)
        duplicate = alice.publish(draft, revision=revision)  # double click / retry
        self.assertEqual(duplicate.status_code, 302)
        self.assertEqual(Discovery.objects.count(), 1)
        self.assertEqual(Version.objects.count(), 1)

        discovery = Discovery.objects.get()
        version = discovery.current_version
        self.assertEqual(version.number, 1)
        self.assertEqual(version.title, "")
        self.assertFalse(version.materials.filter(role=Material.Role.EXTRA).exists())

        anon = Client()
        page = anon.get(discovery.get_absolute_url())
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, ALICE_INSIGHT)
        self.assertContains(page, f"<title>{ALICE_INSIGHT[:89]}")
        self.assertContains(page, 'property="og:title"')
        self.assertContains(page, "Download CSV")
        self.assertContains(page, "View repository")
        self.assertContains(page, hashlib.sha256(ALICE_DATA).hexdigest())
        self.assertContains(page, "growth.csv")
        self.assertNotContains(page, "paper")  # nothing nags about a missing paper

        # Search: insight words, tag, handle.
        for query in ("cork", "crystallography", "@alice", "alice"):
            self.assertContains(anon.get("/", {"q": query}), ALICE_INSIGHT, msg_prefix=query)
        self.assertNotContains(anon.get("/", {"q": "graphene"}), ALICE_INSIGHT)
        self.assertContains(anon.get("/", {"tag": "crystallography"}), ALICE_INSIGHT)
        self.assertContains(anon.get("/u/alice/"), ALICE_INSIGHT)

        data_material = version.materials.get(role=Material.Role.DATA)
        url = reverse("research:version_file", args=[discovery.public_id, 1, data_material.pk])
        response = anon.get(url)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("growth.csv", response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), ALICE_DATA)  # byte-for-byte

    def test_feed_has_one_entry_per_discovery_and_honest_counts(self):
        alice = self.browser("alice")
        discovery = alice.publish_new(ALICE_INSIGHT)
        page = Client().get("/")
        self.assertContains(page, ALICE_INSIGHT, count=1)
        self.assertContains(page, "0 comments")
        self.assertContains(page, f'href="{discovery.get_absolute_url()}#discussion"')


class DiscussionAndNotificationsTest(ProofTestCase):
    """3. Bob asks about the data; Alice is notified and replies."""

    def test_question_notification_reply_and_author_badge(self):
        alice = self.browser("alice")
        bob = self.browser("bob")
        discovery = alice.publish_new(ALICE_INSIGHT, data_bytes=ALICE_DATA)
        version = discovery.current_version
        data_material = version.materials.get(role=Material.Role.DATA)

        found = bob.client.get("/", {"q": "cork"})
        self.assertContains(found, discovery.get_absolute_url())
        self.assertEqual(
            self.download(
                bob.client, reverse("research:version_file", args=[discovery.public_id, 1, data_material.pk])
            ),
            ALICE_DATA,
        )

        response = bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 1]),
            {
                "kind": "question",
                "body": "Was the room temperature controlled across trials?",
                "material": str(data_material.pk),
            },
        )
        self.assertEqual(response.status_code, 302)
        thread = Thread.objects.get()
        self.assertEqual(thread.material, data_material)

        dashboard = alice.client.get(reverse("accounts:dashboard"))
        self.assertContains(dashboard, "@bob posted a question on your discovery")
        self.assertContains(dashboard, "room temperature controlled")
        notification = Notification.objects.get(recipient__username="alice")
        opened = alice.client.get(reverse("discussion:open_notification", args=[notification.pk]))
        self.assertEqual(opened["Location"], f"{version.get_absolute_url()}#thread-{thread.pk}")
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

        response = alice.client.post(
            reverse("discussion:create_reply", args=[thread.pk]),
            {"body": "Yes, 21 °C ± 0.5 throughout; logged in the CSV notes."},
        )
        self.assertEqual(response.status_code, 302)
        bob_page = bob.client.get(discovery.get_absolute_url())
        self.assertContains(bob_page, "21 °C ± 0.5 throughout")
        self.assertContains(bob_page, '<span class="badge-author">Author</span>', count=1)
        self.assertContains(bob.client.get(reverse("accounts:dashboard")), "@alice replied to your question")
        self.assertEqual(Notification.objects.filter(recipient__username="bob").count(), 1)
        self.assertFalse(Notification.objects.filter(recipient__username="alice", actor__username="alice").exists())

        # Feed count reflects the real discussion.
        self.assertContains(Client().get("/"), "2 comments")

    def test_bob_cannot_tamper_with_alices_things(self):
        alice = self.browser("alice")
        bob = self.browser("bob")
        discovery = alice.publish_new(ALICE_INSIGHT)
        draft = alice.new_draft()
        material = alice.material(draft, "data")
        alice.upload(draft, material, "secret.csv", b"x\n1\n")
        thread = Thread.objects.create(
            version=discovery.current_version, author=bob_user(bob), kind="question", body="Q?"
        )
        reply = Reply.objects.create(thread=thread, author=discovery.owner, body="Alice's answer")

        draft.refresh_from_db()
        url = reverse("research:draft", args=[draft.pk])
        self.assertEqual(bob.client.post(url, {"revision": draft.revision, "insight": "hacked"}).status_code, 404)
        self.assertEqual(
            bob.client.post(reverse("research:material_upload", args=[draft.pk, material.pk]), {}).status_code, 404
        )
        self.assertEqual(
            bob.client.post(
                reverse("research:draft_publish", args=[draft.pk]), {"revision": draft.revision, "confirm": "on"}
            ).status_code,
            404,
        )
        self.assertEqual(bob.client.post(reverse("research:draft_discard", args=[draft.pk])).status_code, 404)
        self.assertEqual(bob.client.post(reverse("research:revise", args=[discovery.public_id])).status_code, 403)
        self.assertEqual(
            bob.client.post(
                reverse("research:withdraw", args=[discovery.public_id]), {"reason": "x", "confirm": "on"}
            ).status_code,
            403,
        )
        self.assertEqual(bob.client.post(reverse("discussion:delete_reply", args=[reply.pk])).status_code, 403)

        # Bob's own draft cannot point at Alice's material either.
        bob_draft = bob.new_draft()
        self.assertEqual(
            bob.client.post(reverse("research:material_upload", args=[bob_draft.pk, material.pk]), {}).status_code, 404
        )
        response = bob.save(bob_draft, {f"m-{material.pk}-label": "stolen", f"m-{material.pk}-source": "link"})
        self.assertEqual(response.status_code, 200)

        draft.refresh_from_db()
        material.refresh_from_db()
        reply.refresh_from_db()
        discovery.refresh_from_db()
        self.assertEqual(draft.insight, "")
        self.assertNotEqual(material.label, "stolen")
        self.assertIsNotNone(material.stored_file_id)
        self.assertEqual(reply.body, "Alice's answer")
        self.assertTrue(discovery.is_public)
        self.assertTrue(Draft.objects.filter(pk=draft.pk).exists())


def bob_user(browser):
    from accounts.models import User

    return User.objects.get(username=browser.handle)


class RevisionTest(ProofTestCase):
    """4. v2 changes insight and data; v1 keeps its insight, bytes and discussion."""

    def test_v2_keeps_v1_intact(self):
        alice = self.browser("alice")
        bob = self.browser("bob")
        discovery = alice.publish_new(ALICE_INSIGHT, data_name="growth.csv", data_bytes=ALICE_DATA)
        v1 = discovery.current_version
        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 1]),
            {"kind": "question", "body": "How many trials per surface?"},
        )
        v1_thread = Thread.objects.get()

        response = alice.client.post(reverse("research:revise", args=[discovery.public_id]))
        self.assertEqual(response.status_code, 302)
        revision = Draft.objects.get(discovery=discovery, state=Draft.State.EDITING)
        self.assertEqual(revision.insight, ALICE_INSIGHT)
        # The live page still shows v1 while the revision is being edited.
        self.assertContains(Client().get(discovery.get_absolute_url()), ALICE_INSIGHT)

        new_insight = "Growth rate is about 1.9× faster on cork than steel across 40 trials."
        new_data = ALICE_DATA + b"5,cork,0.80\n6,steel,0.42\n"
        data_material = alice.material(revision, "data")
        self.assertEqual(alice.upload(revision, data_material, "growth-v2.csv", new_data).status_code, 200)
        slides = alice.add_material(revision, "extra", "link")
        alice.save(
            revision,
            {
                "insight": new_insight,
                f"m-{slides.pk}-kind": "slides",
                f"m-{slides.pk}-source": "link",
                f"m-{slides.pk}-url": "https://example.org/slides.pdf",
                f"m-{slides.pk}-label": "Lab meeting slides",
            },
        )
        missing_note = alice.publish(revision, change_note="")
        self.assertEqual(missing_note.status_code, 400)
        self.assertContains(missing_note, "Summarize what changed", status_code=400)
        published = alice.publish(revision, change_note="Added 36 trials and replaced the data file.")
        self.assertEqual(published.status_code, 302)

        discovery.refresh_from_db()
        v2 = discovery.current_version
        self.assertEqual(v2.number, 2)
        fresh = Client()
        latest = fresh.get(discovery.get_absolute_url())
        self.assertContains(latest, new_insight)
        self.assertContains(latest, "Lab meeting slides")
        self.assertContains(latest, "v1 · 1 thread, 0 replies")
        self.assertNotContains(latest, "How many trials per surface?")

        old = Client().get(reverse("research:version", args=[discovery.public_id, 1]))
        self.assertContains(old, ALICE_INSIGHT)
        self.assertNotContains(old, new_insight.split(" across")[0] + "</h1>")
        self.assertContains(old, "How many trials per surface?")
        self.assertContains(old, "You are viewing <strong>version 1</strong>")
        self.assertContains(Client().get(reverse("research:version", args=[discovery.public_id, 2])), new_insight)

        v1_data = v1.materials.get(role=Material.Role.DATA)
        v2_data = v2.materials.get(role=Material.Role.DATA)
        self.assertNotEqual(v1_data.stored_file_id, v2_data.stored_file_id)
        self.assertEqual(
            self.download(fresh, reverse("research:version_file", args=[discovery.public_id, 1, v1_data.pk])),
            ALICE_DATA,
        )
        self.assertEqual(
            self.download(fresh, reverse("research:version_file", args=[discovery.public_id, 2, v2_data.pk])), new_data
        )
        # Material IDs are version-scoped: v2's file is not reachable through v1's URL.
        self.assertEqual(
            fresh.get(reverse("research:version_file", args=[discovery.public_id, 1, v2_data.pk])).status_code, 404
        )

        v1_thread.refresh_from_db()
        self.assertEqual(v1_thread.version, v1)
        self.assertContains(Client().get("/"), new_insight, count=1)
        self.assertNotContains(Client().get("/"), ALICE_INSIGHT)

    def test_stale_revision_conflicts(self):
        alice = self.browser("alice")
        discovery = alice.publish_new(ALICE_INSIGHT)
        draft_a = Draft.objects.get(
            pk=alice.client.post(reverse("research:revise", args=[discovery.public_id])).url.split("/")[2]
        )
        alice.save(draft_a, {"insight": "Revision A"})
        self.assertEqual(alice.publish(draft_a, change_note="A").status_code, 302)
        # A second revision created from a stale base (simulated) must be rejected.
        stale = Draft.objects.create(
            owner=discovery.owner,
            discovery=discovery,
            source_version=Version.objects.get(discovery=discovery, number=1),
        )
        discovery.current_version.copy_content_to(stale)
        stale.save()
        for material in discovery.current_version.materials.all():
            Material.objects.create(
                draft=stale,
                role=material.role,
                source=material.source,
                stored_file=material.stored_file,
                url=material.url,
                revision=material.revision,
                label=material.label,
            )
        response = alice.publish(stale, change_note="B")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Version 2 was published after you started this revision", status_code=400)
        self.assertEqual(discovery.versions.count(), 2)


class SecondDiscoveryAndIsolationTest(ProofTestCase):
    """5. An unrelated discovery with another format; no cross-leaks."""

    def test_two_discoveries_do_not_leak(self):
        alice = self.browser("alice")
        carol = self.browser("carol")
        first = alice.publish_new(ALICE_INSIGHT, data_bytes=ALICE_DATA)
        second_insight = "Hourly bike-share demand peaks 40 minutes earlier on rainy weekdays."
        second = carol.publish_new(
            second_insight,
            data_name="demand.json",
            data_bytes=b'{"rainy": [7.2, 7.4], "dry": [7.9, 8.1]}',
            code_url="https://example.org/carol/bikes",
            weights={
                "weights_policy": "existing",
                "weights_model_id": "example/forecaster-small",
                "weights_revision": "v1.0.3",
                "weights_url": "https://example.org/models/forecaster-small",
            },
        )
        page_one = Client().get(first.get_absolute_url())
        page_two = Client().get(second.get_absolute_url())
        self.assertNotContains(page_one, second_insight)
        self.assertNotContains(page_two, ALICE_INSIGHT)
        self.assertContains(page_two, "Download JSON")
        self.assertNotContains(page_two, "Preview first rows")  # no guessing for non-tabular data
        self.assertContains(page_two, "Open model")
        self.assertContains(page_one, "Preview first rows")
        # A material from one discovery is not downloadable through the other.
        carol_material = second.current_version.materials.get(role=Material.Role.DATA)
        self.assertEqual(
            Client().get(reverse("research:version_file", args=[first.public_id, 1, carol_material.pk])).status_code,
            404,
        )


class ValidationRulesTest(ProofTestCase):
    """6. Missing data/code, weights branches, URLs, size, retries, handles, concurrency."""

    def setUp(self):
        self.alice = self.browser("alice")

    def issues_for(self, draft):
        response = self.alice.publish(draft)
        return response

    def test_missing_data_blocks_publication(self):
        draft = self.alice.new_draft()
        self.alice.save(
            draft,
            {
                "insight": "x",
                "conditions": "c",
                "verification": "v",
                "weights_policy": "none",
                "weights_none_reason": "r",
            },
        )
        response = self.alice.publish(draft)
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Add at least one data file", status_code=400)
        self.assertEqual(Discovery.objects.count(), 0)
        draft.refresh_from_db()
        self.assertEqual(draft.state, Draft.State.EDITING)
        self.assertEqual(draft.insight, "x")

    def test_code_is_optional_and_its_absence_is_labeled(self):
        draft = self.alice.new_draft()
        data = self.alice.material(draft, "data")
        self.alice.upload(draft, data, "obs.csv", b"a,b\n1,2\n")
        self.alice.save(
            draft,
            {
                "insight": "A finding shared without code",
                "conditions": "c",
                "verification": "v",
                "weights_policy": "none",
                "weights_none_reason": "r",
            },
        )
        review = self.alice.client.get(reverse("research:draft_publish", args=[draft.pk]))
        self.assertNotContains(review, "Before you can publish")
        self.assertContains(review, "No code is attached")  # non-blocking advice
        self.assertEqual(self.alice.publish(draft).status_code, 302)
        discovery = Discovery.objects.get()
        self.assertFalse(discovery.current_version.materials.filter(role=Material.Role.CODE).exists())
        self.assertContains(Client().get(discovery.get_absolute_url()), "No code shared with this discovery.")
        self.assertContains(Client().get("/"), "No code shared")

    def test_insight_length_and_confirmation(self):
        draft = self.alice.draft_ready_to_publish("y" * 301)
        response = self.alice.publish(draft)
        self.assertContains(response, "Keep the insight to 300 characters", status_code=400)
        self.alice.save(draft, {"insight": "  " + "y" * 300 + "  "})
        unconfirmed = self.alice.publish(draft, confirm=False)
        self.assertContains(unconfirmed, "Please confirm before publishing", status_code=400)
        self.assertEqual(self.alice.publish(draft).status_code, 302)
        self.assertEqual(Version.objects.get().insight, "y" * 300)

    def test_weight_branches_end_to_end(self):
        cases = [
            (
                {"weights_policy": "existing", "weights_model_id": "org/m", "weights_revision": "abc"},
                "Link to the original public weights",
            ),
            ({"weights_policy": "restricted", "weights_model_id": "vendor-model"}, "Explain what cannot be shared"),
            ({"weights_policy": "none"}, "Briefly say why no model is involved"),
            ({"weights_policy": "new"}, "Upload the checkpoint"),
            ({"weights_policy": ""}, "Choose how model weights are handled"),
        ]
        for weights, message in cases:
            with self.subTest(policy=weights["weights_policy"]):
                draft = self.alice.draft_ready_to_publish("Weights case", weights=weights)
                self.assertContains(self.alice.publish(draft), message, status_code=400)
                self.alice.client.post(reverse("research:draft_discard", args=[draft.pk]))

        restricted = self.alice.draft_ready_to_publish(
            "Restricted model case",
            weights={
                "weights_policy": "restricted",
                "weights_model_id": "vendor-model",
                "weights_revision": "2026-11-01",
                "weights_access": "Via the vendor API.",
                "weights_restriction": "Weights are proprietary.",
            },
        )
        self.assertEqual(self.alice.publish(restricted).status_code, 302)
        page = Client().get(Discovery.objects.get().get_absolute_url())
        self.assertContains(page, "Weights restricted")
        self.assertContains(page, "not downloadable here")
        self.assertNotContains(page, "Open model")
        self.assertContains(Client().get("/"), "Weights restricted")

        new_model = self.alice.draft_ready_to_publish("New model case", weights={"weights_policy": "new"})
        checkpoint = self.alice.add_material(new_model, "weights", "link")
        self.alice.save(
            new_model, {f"m-{checkpoint.pk}-source": "link", f"m-{checkpoint.pk}-url": "https://example.org/ckpt"}
        )
        self.assertContains(self.alice.publish(new_model), "Add the revision", status_code=400)
        self.alice.save(
            new_model, {f"m-{checkpoint.pk}-revision": "r1", "weights_policy": "new", "weights_is_adapter": "1"}
        )
        self.assertContains(self.alice.publish(new_model), "Name the base model", status_code=400)
        self.alice.save(
            new_model, {"weights_policy": "new", "weights_is_adapter": "1", "weights_base_model": "org/base@v1"}
        )
        self.assertEqual(self.alice.publish(new_model).status_code, 302)
        page = Client().get(Discovery.objects.order_by("-pk").first().get_absolute_url())
        self.assertContains(page, "Open model")
        self.assertContains(page, "org/base@v1")

    def test_invalid_urls_rejected(self):
        for bad in (
            "http://example.org/data.csv",
            "ftp://example.org/x",
            "javascript:alert(1)",
            "https://user:pw@example.org/x",
            "not a url",
        ):
            with self.subTest(url=bad):
                draft = self.alice.draft_ready_to_publish("URL case", code_url=bad)
                response = self.alice.publish(draft)
                self.assertEqual(response.status_code, 400)
                self.alice.client.post(reverse("research:draft_discard", args=[draft.pk]))
        self.assertEqual(Discovery.objects.count(), 0)

    @override_settings(PROOF_MAX_UPLOAD_BYTES=1024)
    def test_excessive_size_rejected(self):
        draft = self.alice.new_draft()
        material = self.alice.material(draft, "data")
        response = self.alice.upload(draft, material, "big.csv", b"x" * 4096)
        self.assertEqual(response.status_code, 413)
        self.assertIn("limit", response.json()["error"])
        material.refresh_from_db()
        self.assertIsNone(material.stored_file_id)
        self.assertFalse(StoredFile.objects.filter(status=StoredFile.Status.READY).exists())

    @override_settings(PROOF_ACCOUNT_QUOTA_BYTES=100)
    def test_quota_enforced(self):
        draft = self.alice.new_draft()
        material = self.alice.material(draft, "data")
        self.assertEqual(self.alice.upload(draft, material, "a.csv", b"x" * 80).status_code, 200)
        other = self.alice.add_material(draft, "data")
        response = self.alice.upload(draft, other, "b.csv", b"x" * 80)
        self.assertEqual(response.status_code, 413)
        self.assertIn("quota", response.json()["error"])

    def test_disallowed_format_and_failed_upload_retry(self):
        draft = self.alice.new_draft()
        material = self.alice.material(draft, "data")
        response = self.alice.upload(draft, material, "tool.exe", b"MZ...")
        self.assertEqual(response.status_code, 400)
        self.assertIn("HTTPS link", response.json()["error"])

        from unittest import mock

        from research import services

        with mock.patch.object(services, "private_storage") as broken:
            broken.return_value.save.side_effect = OSError("disk full")
            failed = self.alice.upload(draft, material, "data.csv", b"a,b\n1,2\n")
        self.assertEqual(failed.status_code, 500)
        self.assertFalse(failed.json()["ok"])
        material.refresh_from_db()
        self.assertIsNone(material.stored_file_id)  # never shown as ready
        self.assertTrue(StoredFile.objects.filter(status=StoredFile.Status.FAILED).exists())

        retried = self.alice.upload(draft, material, "data.csv", b"a,b\n1,2\n")
        self.assertEqual(retried.status_code, 200)
        material.refresh_from_db()
        self.assertTrue(material.stored_file.is_ready)

    def test_duplicate_handles_rejected(self):
        for handle in ("alice", "ALICE", "Alice"):
            with self.subTest(handle=handle):
                response = Browser().signup(handle)
                self.assertEqual(response.status_code, 400)
                self.assertContains(response, "already taken", status_code=400)
        self.assertContains(Browser().signup("admin"), "reserved", status_code=400)
        self.assertContains(Browser().signup("a"), "3–30", status_code=400)

    def test_concurrent_editing_is_detected(self):
        draft = self.alice.new_draft()
        second_device = Browser("alice")
        second_device.login()
        draft.refresh_from_db()
        base = draft.revision
        first = self.alice.save(draft, {"insight": "From laptop"}, revision=base)
        self.assertEqual(first.status_code, 200)
        stale = second_device.save(draft, {"insight": "From phone"}, revision=base)
        self.assertEqual(stale.status_code, 409)
        self.assertTrue(stale.json()["conflict"])
        draft.refresh_from_db()
        self.assertEqual(draft.insight, "From laptop")

    def test_unauthorized_deletion(self):
        bob = self.browser("bob")
        discovery = self.alice.publish_new(ALICE_INSIGHT)
        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 1]),
            {"kind": "comment", "body": "Bob's note"},
        )
        thread = Thread.objects.get()
        anon = Client()
        self.assertEqual(anon.post(reverse("discussion:delete_thread", args=[thread.pk])).status_code, 302)
        self.assertEqual(self.alice.client.post(reverse("discussion:delete_thread", args=[thread.pk])).status_code, 403)
        thread.refresh_from_db()
        self.assertEqual(thread.body, "Bob's note")

        self.alice.client.post(reverse("discussion:create_reply", args=[thread.pk]), {"body": "Alice replies"})
        self.assertEqual(bob.client.post(reverse("discussion:delete_thread", args=[thread.pk])).status_code, 302)
        page = anon.get(discovery.get_absolute_url())
        self.assertContains(page, "deleted by its author")
        self.assertContains(page, "Alice replies")  # replies preserved under the tombstone
        self.assertNotContains(page, "Bob&#x27;s note")

    def test_cross_version_thread_references_rejected(self):
        bob = self.browser("bob")
        discovery = self.alice.publish_new(ALICE_INSIGHT)
        v1_material = discovery.current_version.materials.get(role=Material.Role.DATA)
        revision_url = self.alice.client.post(reverse("research:revise", args=[discovery.public_id])).url
        draft = Draft.objects.get(pk=revision_url.split("/")[2])
        self.alice.save(draft, {"insight": "Second version"})
        self.alice.publish(draft, change_note="v2")
        discovery.refresh_from_db()

        # Thread on v2 about a v1 artifact: rejected.
        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 2]),
            {"kind": "question", "body": "About old data", "material": str(v1_material.pk)},
        )
        self.assertFalse(Thread.objects.exists())
        # New threads on an old version: rejected.
        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 1]), {"kind": "question", "body": "Late"}
        )
        self.assertFalse(Thread.objects.exists())
        # Garbage material id: rejected without a server error.
        response = bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 2]),
            {"kind": "question", "body": "x", "material": "not-a-uuid"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Thread.objects.exists())

        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 2]), {"kind": "question", "body": "One"}
        )
        bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 2]), {"kind": "question", "body": "Two"}
        )
        one, two = Thread.objects.order_by("pk")
        reply_in_two = Reply.objects.create(thread=two, author=one.author, body="in two")
        bob.client.post(reverse("discussion:create_reply", args=[one.pk]), {"body": "cross", "parent": reply_in_two.pk})
        self.assertFalse(Reply.objects.filter(body="cross").exists())

    def test_optional_materials_add_reorder_remove(self):
        draft = self.alice.draft_ready_to_publish("Optional materials case")
        first = self.alice.add_material(draft, "extra", "link")
        second = self.alice.add_material(draft, "extra", "link")
        third = self.alice.add_material(draft, "extra", "link")
        self.alice.save(
            draft,
            {
                f"m-{first.pk}-kind": "paper",
                f"m-{first.pk}-url": "https://example.org/paper.pdf",
                f"m-{first.pk}-label": "Paper",
                f"m-{second.pk}-kind": "video",
                f"m-{second.pk}-url": "https://example.org/video",
                f"m-{second.pk}-label": "Video",
                f"m-{third.pk}-kind": "video",
                f"m-{third.pk}-url": "https://example.org/video2",
                f"m-{third.pk}-label": "Second video",
            },
        )
        self.alice.save(draft, {}, action=f"up:{third.pk}")
        self.alice.save(draft, {}, action=f"up:{third.pk}")
        self.alice.save(draft, {}, action=f"remove:{second.pk}")
        order = list(draft.materials.filter(role="extra").order_by("position").values_list("label", flat=True))
        self.assertEqual(order, ["Second video", "Paper"])
        self.assertEqual(self.alice.publish(draft).status_code, 302)
        page = Client().get(Discovery.objects.get().get_absolute_url()).content.decode()
        self.assertLess(page.index("Second video"), page.index("Paper"))
        self.assertIn("Watch video", page)
        self.assertIn("Read paper", page)

    def test_non_js_form_path_saves_and_uploads(self):
        draft = self.alice.new_draft()
        material = self.alice.material(draft, "data")
        from django.core.files.uploadedfile import SimpleUploadedFile

        draft.refresh_from_db()
        response = self.alice.client.post(
            reverse("research:draft", args=[draft.pk]),
            {
                "revision": draft.revision,
                "action": "save",
                "insight": "Plain form",
                f"m-{material.pk}-file": SimpleUploadedFile("x.csv", b"a\n1\n"),
            },
        )
        self.assertEqual(response.status_code, 302)
        material.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual(draft.insight, "Plain form")
        self.assertEqual(material.stored_file.original_name, "x.csv")

    def test_discard_cleans_up_only_unreferenced_files(self):
        discovery = self.alice.publish_new(ALICE_INSIGHT)
        published_file = discovery.current_version.materials.get(role="data").stored_file
        revision = Draft.objects.get(
            pk=self.alice.client.post(reverse("research:revise", args=[discovery.public_id])).url.split("/")[2]
        )
        extra = self.alice.add_material(revision, "data")
        self.alice.upload(revision, extra, "scratch.csv", b"tmp\n1\n")
        scratch = Material.objects.get(pk=extra.pk).stored_file
        self.alice.client.post(reverse("research:draft_discard", args=[revision.pk]))
        self.assertFalse(StoredFile.objects.filter(pk=scratch.pk).exists())
        self.assertTrue(StoredFile.objects.filter(pk=published_file.pk).exists())
        self.assertEqual(
            self.download(
                Client(),
                reverse(
                    "research:version_file",
                    args=[discovery.public_id, 1, discovery.current_version.materials.get(role="data").pk],
                ),
            ),
            b"run,value\n1,0.5\n2,0.7\n",
        )


class ModerationAndSafetyTest(ProofTestCase):
    """7. Reports, staff-only hiding and restoring, withdrawal, inert user input."""

    def setUp(self):
        self.alice = self.browser("alice")
        self.bob = self.browser("bob")
        self.staff = self.browser("moira")
        from accounts.models import User

        User.objects.filter(username="moira").update(is_staff=True)
        self.discovery = self.alice.publish_new(ALICE_INSIGHT)

    def test_report_hide_restore_comment(self):
        self.bob.client.post(
            reverse("discussion:create_thread", args=[self.discovery.public_id, 1]),
            {"kind": "comment", "body": "Buy cheap watches at spam.example"},
        )
        thread = Thread.objects.get()
        report_url = reverse("moderation:report", args=["thread", thread.pk])
        self.assertEqual(Client().get(report_url).status_code, 302)
        self.assertEqual(self.alice.client.post(report_url, {"reason": "spam", "details": "Ad"}).status_code, 302)
        report = Report.objects.get()

        for client in (self.alice.client, self.bob.client):
            self.assertEqual(client.get(reverse("moderation:queue")).status_code, 403)
            response = client.post(
                reverse("moderation:act"),
                {"action": "hide", "target_type": "thread", "target_id": thread.pk, "reason": "x"},
            )
            self.assertEqual(response.status_code, 403)
        self.assertEqual(Client().get(reverse("moderation:queue")).status_code, 302)

        queue = self.staff.client.get(reverse("moderation:queue"))
        self.assertContains(queue, "Buy cheap watches")
        no_reason = self.staff.client.post(
            reverse("moderation:act"),
            {"action": "hide", "report": report.pk, "target_type": "thread", "target_id": thread.pk, "reason": ""},
        )
        self.assertEqual(no_reason.status_code, 302)
        thread.refresh_from_db()
        self.assertFalse(thread.is_hidden)

        self.staff.client.post(
            reverse("moderation:act"),
            {
                "action": "hide",
                "report": report.pk,
                "target_type": "thread",
                "target_id": thread.pk,
                "reason": "Commercial spam",
            },
        )
        thread.refresh_from_db()
        report.refresh_from_db()
        self.assertTrue(thread.is_hidden)
        self.assertEqual(report.status, Report.Status.RESOLVED)
        page = Client().get(self.discovery.get_absolute_url())
        self.assertNotContains(page, "Buy cheap watches")
        self.assertContains(page, "hidden by moderators")
        self.assertContains(Client().get("/"), "0 comments")
        snippet = Notification.objects.get(recipient__username="alice").snippet()
        self.assertIsNone(snippet)
        self.assertNotContains(self.alice.client.get(reverse("accounts:dashboard")), "Buy cheap watches")

        self.staff.client.post(
            reverse("moderation:act"),
            {"action": "restore", "target_type": "thread", "target_id": thread.pk, "reason": "Appeal accepted"},
        )
        thread.refresh_from_db()
        self.assertFalse(thread.is_hidden)
        self.assertContains(Client().get(self.discovery.get_absolute_url()), "Buy cheap watches")
        self.assertEqual(
            list(ModerationEvent.objects.order_by("created_at").values_list("action", flat=True)), ["hide", "restore"]
        )

    def test_hidden_discovery_enforced_everywhere(self):
        self.bob.client.post(
            reverse("moderation:report", args=["discovery", self.discovery.public_id]), {"reason": "sensitive"}
        )
        self.staff.client.post(
            reverse("moderation:act"),
            {
                "action": "hide",
                "target_type": "discovery",
                "target_id": self.discovery.public_id,
                "reason": "Contains personal data",
            },
        )
        data_material = self.discovery.current_version.materials.get(role="data")
        file_url = reverse("research:version_file", args=[self.discovery.public_id, 1, data_material.pk])
        anon = Client()
        self.assertEqual(anon.get(self.discovery.get_absolute_url()).status_code, 404)
        self.assertEqual(anon.get(file_url).status_code, 404)
        self.assertNotContains(anon.get("/"), ALICE_INSIGHT)
        self.assertNotContains(anon.get("/", {"q": "cork"}), ALICE_INSIGHT)
        self.assertNotContains(anon.get("/u/alice/"), ALICE_INSIGHT)
        self.assertNotContains(anon.get(self.discovery.get_absolute_url()), ALICE_INSIGHT, status_code=404)
        owner_view = self.alice.client.get(self.discovery.get_absolute_url())
        self.assertContains(owner_view, "Hidden by moderators")
        self.assertEqual(self.alice.client.get(file_url).status_code, 200)

    def test_withdrawal_blocks_downloads_and_keeps_audit_trail(self):
        data_material = self.discovery.current_version.materials.get(role="data")
        file_url = reverse("research:version_file", args=[self.discovery.public_id, 1, data_material.pk])
        withdraw_url = reverse("research:withdraw", args=[self.discovery.public_id])
        self.assertEqual(
            self.alice.client.post(withdraw_url, {"reason": "Calibration error"}).status_code, 400
        )  # needs confirmation
        self.assertEqual(
            self.alice.client.post(
                withdraw_url, {"reason": "Calibration error in the scale", "confirm": "on"}
            ).status_code,
            302,
        )

        anon = Client()
        notice = anon.get(self.discovery.get_absolute_url())
        self.assertEqual(notice.status_code, 410)
        self.assertContains(notice, "withdrawn", status_code=410)
        self.assertContains(notice, "Calibration error in the scale", status_code=410)
        self.assertNotContains(notice, ALICE_INSIGHT, status_code=410)
        self.assertEqual(anon.get(reverse("research:version", args=[self.discovery.public_id, 1])).status_code, 410)
        self.assertEqual(anon.get(file_url).status_code, 410)
        self.assertEqual(self.alice.client.get(file_url).status_code, 410)
        self.assertNotContains(anon.get("/"), ALICE_INSIGHT)
        self.assertNotContains(anon.get("/u/alice/"), ALICE_INSIGHT)
        self.assertEqual(
            self.alice.client.post(reverse("research:revise", args=[self.discovery.public_id])).status_code, 302
        )
        self.assertFalse(Draft.objects.filter(discovery=self.discovery, state=Draft.State.EDITING).exists())
        self.assertTrue(Version.objects.filter(discovery=self.discovery).exists())  # audit trail kept
        self.assertTrue(ModerationEvent.objects.filter(action="withdraw", discovery=self.discovery).exists())

    def test_script_like_input_is_inert(self):
        payload = '<script>alert("x")</script><img src=x onerror=alert(1)>'
        draft = self.alice.draft_ready_to_publish(
            f"Inert {payload} text", extra={"conditions": payload, "tags_text": payload}
        )
        self.assertEqual(self.alice.publish(draft).status_code, 302)
        discovery = Discovery.objects.order_by("-pk").first()
        self.bob.client.post(
            reverse("discussion:create_thread", args=[discovery.public_id, 1]), {"kind": "comment", "body": payload}
        )
        self.alice.client.post(reverse("accounts:profile_edit"), {"display_name": payload, "bio": payload, "link": ""})
        for url in (discovery.get_absolute_url(), "/", "/u/alice/", reverse("accounts:dashboard")):
            client = self.alice.client
            content = client.get(url).content.decode()
            self.assertNotIn("<script>alert", content, url)
            self.assertNotIn("<img src=x", content, url)
        self.assertIn("&lt;script&gt;", Client().get(discovery.get_absolute_url()).content.decode())

    def test_security_headers_and_download_safety(self):
        response = Client().get("/")
        self.assertIn("script-src 'self'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        data_material = self.discovery.current_version.materials.get(role="data")
        download = Client().get(reverse("research:version_file", args=[self.discovery.public_id, 1, data_material.pk]))
        self.assertEqual(download["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", download["Content-Security-Policy"])
        self.assertTrue(download["Repr-Digest"].startswith("sha-256=:"))


class ThrottlingTest(ProofTestCase):
    """Basic throttling for signups, comments and uploads."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    def test_limits_apply(self):
        limits = {
            "signup": (2, 3600),
            "login": (50, 600),
            "comment": (1, 600),
            "upload": (1, 3600),
            "report": (5, 3600),
        }
        with override_settings(PROOF_RATELIMIT_ENABLED=True, PROOF_RATE_LIMITS=limits):
            self.assertEqual(Browser().signup("first").status_code, 302)
            alice = Browser()
            self.assertEqual(alice.signup("alice").status_code, 302)
            blocked = Browser().signup("third")
            self.assertContains(blocked, "Too many sign-ups", status_code=400)

            draft = alice.new_draft()
            material = alice.material(draft, "data")
            self.assertEqual(alice.upload(draft, material, "a.csv", b"a\n1\n").status_code, 200)
            self.assertEqual(alice.upload(draft, material, "b.csv", b"b\n2\n").status_code, 429)

        discovery = alice.publish_new(ALICE_INSIGHT)
        with override_settings(PROOF_RATELIMIT_ENABLED=True, PROOF_RATE_LIMITS=limits):
            url = reverse("discussion:create_thread", args=[discovery.public_id, 1])
            alice.client.post(url, {"kind": "comment", "body": "first"})
            alice.client.post(url, {"kind": "comment", "body": "second"})
        self.assertEqual(Thread.objects.count(), 1)


class ShareCardTest(ProofTestCase):
    """Open Graph / X large cards: real PNGs for public work, nothing for hidden or withdrawn work."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.alice = self.browser("alice", "Alice Example")

    def card(self, client, discovery, number=1):
        return client.get(reverse("research:version_card", args=[discovery.public_id, number]))

    def test_public_discovery_has_large_card(self):
        from io import BytesIO

        from PIL import Image

        discovery = self.alice.publish_new(ALICE_INSIGHT)
        page = Client().get(discovery.get_absolute_url())
        card_path = reverse("research:version_card", args=[discovery.public_id, 1])
        self.assertContains(page, f'<meta property="og:image" content="http://testserver{card_path}">')
        self.assertContains(page, '<meta name="twitter:card" content="summary_large_image">')
        response = self.card(Client(), discovery)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(Image.open(BytesIO(response.content)).size, (1200, 630))

        home = Client().get("/")
        self.assertContains(home, 'property="og:image"')
        site = Client().get(reverse("research:site_card"))
        self.assertEqual(site.status_code, 200)
        self.assertEqual(Image.open(BytesIO(site.content)).size, (1200, 630))

    def test_non_latin_insight_still_renders(self):
        discovery = self.alice.publish_new("对于层级分类，只需让图像与每一层级分别做对比学习。")
        self.assertEqual(self.card(Client(), discovery).status_code, 200)

    def test_hidden_and_withdrawn_work_has_no_card_even_when_cached(self):
        discovery = self.alice.publish_new(ALICE_INSIGHT)
        self.assertEqual(self.card(Client(), discovery).status_code, 200)  # now cached
        Discovery.objects.filter(pk=discovery.pk).update(is_hidden=True)
        self.assertEqual(self.card(Client(), discovery).status_code, 404)
        self.assertNotContains(self.alice.client.get(discovery.get_absolute_url()), 'property="og:image"')
        Discovery.objects.filter(pk=discovery.pk).update(is_hidden=False, status=Discovery.Status.WITHDRAWN)
        self.assertEqual(self.card(Client(), discovery).status_code, 404)

    def test_each_version_gets_its_own_card(self):
        discovery = self.alice.publish_new(ALICE_INSIGHT)
        revision = Draft.objects.get(
            pk=self.alice.client.post(reverse("research:revise", args=[discovery.public_id])).url.split("/")[2]
        )
        self.alice.save(revision, {"insight": "A sharper second version of the finding."})
        self.alice.publish(revision, change_note="Sharper wording")
        v1, v2 = self.card(Client(), discovery, 1), self.card(Client(), discovery, 2)
        self.assertEqual((v1.status_code, v2.status_code), (200, 200))
        self.assertNotEqual(v1.content, v2.content)
        latest = Client().get(discovery.get_absolute_url())
        self.assertContains(latest, reverse("research:version_card", args=[discovery.public_id, 2]))


class ShareCardCacheTest(ProofTestCase):
    def test_renaming_the_author_refreshes_the_card(self):
        from django.core.cache import cache

        cache.clear()
        alice = self.browser("alice", "Old Name")
        discovery = alice.publish_new(ALICE_INSIGHT)
        url = reverse("research:version_card", args=[discovery.public_id, 1])
        before = Client().get(url).content
        alice.client.post(reverse("accounts:profile_edit"), {"display_name": "New Name", "bio": "", "link": ""})
        self.assertNotEqual(Client().get(url).content, before)
