"""Tests for the optional example. They opt in explicitly; the platform suite never needs it."""

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, modify_settings, override_settings

from research import viewers
from research.models import Discovery, Material
from synthetic_example.data import outcomes_csv, recall_summary


class SyntheticDataTest(TestCase):
    def test_counts_and_metrics_match_the_specification(self):
        import csv
        import io

        records = list(csv.DictReader(io.StringIO(outcomes_csv().decode())))
        self.assertEqual(len(records), 100)
        summary = recall_summary(records)
        self.assertEqual(summary["groups"]["common"]["n"], 90)
        self.assertEqual(summary["groups"]["rare"]["n"], 10)
        self.assertAlmostEqual(summary["a_per_query"], 0.83)
        self.assertAlmostEqual(summary["b_per_query"], 0.80)
        self.assertAlmostEqual(summary["a_equal_groups"], 0.55)
        self.assertAlmostEqual(summary["b_equal_groups"], 0.80)


@modify_settings(INSTALLED_APPS={"append": "synthetic_example"})
@override_settings(PROOF_EXAMPLE_ENABLED=True)
class SeedCommandTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # The app is uninstalled again; keep the platform's viewer registry clean.
        viewers.unregister("synthetic-recall-at-1")

    def test_seed_is_idempotent_labeled_and_uses_the_platform(self):
        call_command("seed_example", stdout=StringIO())
        call_command("seed_example", stdout=StringIO())
        self.assertEqual(Discovery.objects.count(), 1)
        discovery = Discovery.objects.get()
        version = discovery.current_version
        self.assertTrue(discovery.owner.is_synthetic)
        self.assertTrue(version.insight.startswith("Synthetic example"))
        self.assertFalse(version.materials.filter(role=Material.Role.EXTRA).exists())  # zero attachments
        self.assertFalse(discovery.owner.has_usable_password())

        page = Client().get(discovery.get_absolute_url())
        self.assertContains(page, "Synthetic example")
        self.assertContains(page, "Optional viewer for this schema")
        self.assertContains(page, 'data-metric="a-per-query">83%')
        self.assertContains(page, 'data-metric="b-per-query">80%')
        self.assertContains(page, 'data-metric="a-equal">55%')
        self.assertContains(page, 'data-metric="b-equal">80%')
        self.assertContains(page, "Download CSV")  # the generic download stays

    @override_settings(PROOF_MODE="production")
    def test_refuses_in_production(self):
        with self.assertRaises(CommandError):
            call_command("seed_example")
        self.assertEqual(Discovery.objects.count(), 0)
