"""End-to-end browser test: two isolated browser contexts against a live server.

Requires Playwright and a Chromium-family browser:

    python -m playwright install chromium      # or set PROOF_BROWSER_CHANNEL=chrome

Set PROOF_SCREENSHOT_DIR to keep screenshots (e.g. docs/screenshots). The test
is skipped, with a reason, when no browser is available.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import tag

from research.models import Discovery, Material

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - dev dependency missing
    sync_playwright = None

PASSWORD = "a-long-test-passphrase-42"
INSIGHT_V1 = "Sourdough rises 30% higher when the starter is fed at a 1:5:5 ratio instead of 1:1:1."
INSIGHT_V2 = "Sourdough rises about 25% higher with a 1:5:5 starter feed, across 12 bakes."
CSV_V1 = b"bake,ratio,rise_cm\n1,1:1:1,4.1\n2,1:5:5,5.4\n3,1:1:1,4.0\n4,1:5:5,5.2\n"
CSV_V2 = CSV_V1 + b"5,1:1:1,4.3\n6,1:5:5,5.3\n"


@tag("browser")
class TwoBrowserReleaseTest(StaticLiveServerTestCase):
    """The release test from the spec, in real browsers."""

    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise cls.failureException("playwright is not installed (pip install -r requirements-dev.txt)")
        os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")  # Playwright's sync API runs an event loop
        super().setUpClass()
        cls.playwright = sync_playwright().start()
        cls.browser = None
        errors = []
        channels = [os.environ.get("PROOF_BROWSER_CHANNEL") or None, "chrome", "msedge"]
        for channel in dict.fromkeys(channels):
            try:
                cls.browser = (
                    cls.playwright.chromium.launch(channel=channel) if channel else cls.playwright.chromium.launch()
                )
                break
            except Exception as exc:  # try the next installed browser
                errors.append(f"{channel or 'bundled chromium'}: {str(exc).splitlines()[0]}")
        if cls.browser is None:
            cls.playwright.stop()
            super().tearDownClass()
            import unittest

            raise unittest.SkipTest("No Chromium-family browser available: " + " | ".join(errors))
        cls.shots = Path(os.environ["PROOF_SCREENSHOT_DIR"]) if os.environ.get("PROOF_SCREENSHOT_DIR") else None
        if cls.shots:
            cls.shots.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="proof-browser-"))

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "browser", None):
            cls.browser.close()
            cls.playwright.stop()
        super().tearDownClass()

    # -- helpers -------------------------------------------------------------

    def context(self, width=1440, height=900, **kwargs):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True, **kwargs)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        self.page_errors = getattr(self, "page_errors", [])
        page.on("pageerror", lambda exc: self.page_errors.append(str(exc)))
        return ctx, page

    def shot(self, page, name, full_page=True):
        if self.shots:
            page.screenshot(path=str(self.shots / f"{name}.png"), full_page=full_page)

    def assert_no_horizontal_overflow(self, page, label):
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        self.assertLessEqual(overflow, 0, f"horizontal overflow of {overflow}px on {label}")

    def signup(self, page, handle, display_name=""):
        page.goto(self.live_server_url + "/signup/")
        page.fill("#id_username", handle)
        if display_name:
            page.fill("#id_display_name", display_name)
        page.fill("#id_password1", PASSWORD)
        page.fill("#id_password2", PASSWORD)
        page.click("form button[type=submit]")
        page.wait_for_url("**/me/")

    def write(self, name, content: bytes) -> str:
        path = self.tmp / name
        path.write_bytes(content)
        return str(path)

    def wait_saved(self, page):
        expect(page.locator("#save-status")).to_have_class("save-status saved", timeout=15000)

    # -- the scenario ------------------------------------------------------

    def test_release_scenario(self):
        base = self.live_server_url

        # Empty start, anonymous visitor.
        anon_ctx, anon = self.context()
        anon.goto(base + "/")
        expect(anon.locator("text=No discoveries yet")).to_be_visible()
        self.shot(anon, "feed-empty")

        # Keyboard: the first Tab reaches the skip link, which moves focus to main.
        anon.keyboard.press("Tab")
        self.assertEqual(anon.evaluate("document.activeElement.textContent.trim()"), "Skip to content")
        outline = anon.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        self.assertNotEqual(outline, "none", "focus must be visible")
        anon.keyboard.press("Enter")
        self.assertEqual(anon.evaluate("document.activeElement.id"), "main")

        # Alice: sign up and compose a discovery with no paper.
        alice_ctx, alice = self.context()
        self.signup(alice, "alice", "Alice Ng")
        alice.click("text=New discovery")
        alice.wait_for_url("**/drafts/**")
        draft_url = alice.url
        alice.fill("#id_insight", INSIGHT_V1)

        data_row = alice.locator("#section-data .material").first
        # First upload attempt fails at the network level; the UI must say so and offer a retry.
        alice.route("**/upload/", lambda route: route.abort())
        data_row.locator("input[type=file]").set_input_files(self.write("bakes.csv", CSV_V1))
        expect(data_row.locator(".status-bad")).to_contain_text("Upload failed")
        expect(data_row.locator(".status-ok")).to_have_count(0)
        alice.unroute("**/upload/")
        data_row.locator("text=Retry upload").click()
        expect(data_row.locator(".status-ok")).to_be_visible()

        code_row = alice.locator("#section-code .material").first
        code_row.locator("label:has-text('HTTPS link')").click()
        code_row.locator("input[name$='-url']").fill("https://example.org/alice/sourdough-analysis")
        code_row.locator("input[name$='-revision']").fill("4f2c9e1")
        alice.locator("label.choice:has-text('No model involved')").click()
        alice.fill("#id_weights_none_reason", "Kitchen measurements, no model.")
        alice.fill("#id_conditions", "Same flour, 24 °C kitchen, rise measured after 4 hours in a 1 L glass jar.")
        alice.fill("#id_verification", "Compare rise_cm by ratio in bakes.csv; 1:5:5 rows average about 30% higher.")
        self.wait_saved(alice)
        expect(alice.locator("#preview-region .insight")).to_have_text(INSIGHT_V1)
        unlabeled = alice.evaluate(
            """[...document.querySelectorAll('#draft-form input:not([type=hidden]), #draft-form textarea, #draft-form select')]
                 .filter(el => !(el.labels && el.labels.length) && !el.getAttribute('aria-label'))
                 .map(el => el.name)"""
        )
        self.assertEqual(unlabeled, [], "every composer control needs a label")
        alice.evaluate("window.scrollTo(0, 0)")
        self.shot(alice, "composer", full_page=False)

        # Recover the draft from a second, independent session (another device).
        device_ctx, device = self.context()
        device.goto(base + "/login/")
        device.fill("#id_username", "alice")
        device.fill("#id_password", PASSWORD)
        device.click("form button[type=submit]")
        device.goto(draft_url)
        expect(device.locator("#id_insight")).to_have_value(INSIGHT_V1)
        expect(device.locator("#section-data .file-ready")).to_contain_text("bakes.csv")
        device_ctx.close()

        # Bob cannot open the private draft.
        bob_ctx, bob = self.context()
        self.signup(bob, "bob")
        response = bob.goto(draft_url)
        self.assertEqual(response.status, 404)

        alice.click("button[value=review]")
        alice.wait_for_url("**/publish/")
        expect(alice.locator(".review-frame .insight")).to_have_text(INSIGHT_V1)
        alice.check("input[name=confirm]")
        alice.click("button:has-text('Publish')")
        alice.wait_for_url("**/d/**")
        expect(alice.locator("text=Your discovery is public")).to_be_visible()
        discovery = Discovery.objects.get()
        latest_url = base + discovery.get_absolute_url()
        v1_url = base + f"/d/{discovery.public_id}/v/1/"
        self.assertEqual(Discovery.objects.count(), 1)

        # Bob finds it, downloads the real bytes and asks about the data.
        bob.goto(base + "/")
        bob.fill("#search-q", "sourdough")
        bob.click("form[role=search] button")
        expect(bob.locator(".entry-insight")).to_have_text(INSIGHT_V1)
        self.shot(bob, "feed")
        bob.click(".entry-insight a")
        expect(bob.locator("h1.insight")).to_have_text(INSIGHT_V1)
        with bob.expect_download() as download:
            bob.click("text=Download CSV")
        self.assertEqual(Path(download.value.path()).read_bytes(), CSV_V1)
        self.shot(bob, "discovery-paper-free")
        bob.select_option("#thread-material", label="Experimental data: bakes.csv")
        bob.fill("#thread-body", "Was the flour from the same bag for every bake?")
        bob.click("#new-thread button[type=submit]")
        expect(bob.locator(".thread > .post-body")).to_have_text("Was the flour from the same bag for every bake?")

        # Alice sees the notification after a refresh and replies.
        alice.goto(base + "/me/")
        expect(alice.locator(".notification.unread")).to_contain_text("@bob posted a question")
        self.shot(alice, "dashboard")
        alice.click(".notification a.row-title")
        alice.locator(".thread .reply-box summary").first.click()
        alice.locator(".thread .reply-box textarea").first.fill("Yes, one 5 kg bag of the same flour for all bakes.")
        alice.locator(".thread .reply-box button[type=submit]").first.click()

        bob.reload()
        reply = bob.locator(".reply").first
        expect(reply).to_contain_text("one 5 kg bag")
        expect(reply.locator(".badge-author")).to_have_text("Author")
        expect(bob.locator(".thread > .post-meta .badge-author")).to_have_count(0)
        bob.locator("#discussion").scroll_into_view_if_needed()
        self.shot(bob, "discussion", full_page=False)

        # Alice publishes v2: new insight, replaced data, an optional attachment.
        alice.goto(latest_url)
        alice.click("button:has-text('Create revision')")
        alice.wait_for_url("**/drafts/**")
        alice.fill("#id_insight", INSIGHT_V2)
        data_row = alice.locator("#section-data .material").first
        data_row.locator("input[type=file]").set_input_files(self.write("bakes-v2.csv", CSV_V2))
        expect(data_row.locator(".file-ready")).to_contain_text("bakes-v2.csv")
        alice.locator("#section-more > summary").click()
        alice.click("button[value='add:extra:link']")
        extra_row = alice.locator("#section-extra .material").first
        expect(extra_row).to_be_visible()
        extra_row.locator("select[name$='-kind']").select_option("figure")
        extra_row.locator("input[name$='-url']").fill("https://example.org/alice/rise-chart.png")
        extra_row.locator("input[name$='-label']").fill("Rise chart")
        alice.fill("#id_change_note", "Added 8 bakes; replaced the data file and added a chart.")
        self.wait_saved(alice)
        alice.click("button[value=review]")
        alice.wait_for_url("**/publish/")
        alice.check("input[name=confirm]")
        alice.click("button:has-text('Publish version 2')")
        alice.wait_for_url("**/d/**")
        expect(alice.locator("h1.insight")).to_have_text(INSIGHT_V2)

        # Fresh browsers: the short URL is v2, the v1 URL is still v1 with its discussion and bytes.
        fresh_ctx, fresh = self.context()
        fresh.goto(latest_url)
        expect(fresh.locator("h1.insight")).to_have_text(INSIGHT_V2)
        expect(fresh.locator("text=Rise chart")).to_be_visible()
        expect(fresh.locator(".earlier")).to_contain_text("v1 · 1 thread, 1 reply")
        fresh.goto(v1_url)
        expect(fresh.locator("h1.insight")).to_have_text(INSIGHT_V1)
        expect(fresh.locator(".thread > .post-body")).to_have_text("Was the flour from the same bag for every bake?")
        with fresh.expect_download() as download:
            fresh.click("text=Download CSV")
        self.assertEqual(Path(download.value.path()).read_bytes(), CSV_V1)
        fresh_ctx.close()
        v2_file = discovery.versions.get(number=2).materials.get(role=Material.Role.DATA).stored_file
        self.assertEqual(v2_file.sha256, hashlib.sha256(CSV_V2).hexdigest())

        # Layout at 1440 px and 390 px: no horizontal overflow on the main pages.
        for path in ("/", discovery.get_absolute_url(), "/u/alice/", "/signup/"):
            anon.goto(base + path)
            self.assert_no_horizontal_overflow(anon, f"1440px {path}")
        mobile_ctx, mobile = self.context(390, 844, device_scale_factor=2, is_mobile=True, has_touch=True)
        for path in ("/", discovery.get_absolute_url(), v1_url.replace(base, ""), "/u/alice/"):
            mobile.goto(base + path)
            self.assert_no_horizontal_overflow(mobile, f"390px {path}")
        mobile.goto(latest_url)
        self.shot(mobile, "discovery-mobile")
        mobile.goto(base + "/login/")
        mobile.fill("#id_username", "alice")
        mobile.fill("#id_password", PASSWORD)
        mobile.click("form button[type=submit]")
        mobile.goto(base + "/new/")
        self.assert_no_horizontal_overflow(mobile, "390px composer")
        mobile_ctx.close()

        self.assertEqual(self.page_errors, [], "JavaScript errors were raised")
        for ctx in (anon_ctx, alice_ctx, bob_ctx):
            ctx.close()
