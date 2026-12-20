"""Seed one clearly labeled synthetic discovery (development only, idempotent).

    PROOF_EXAMPLE_ENABLED=true python manage.py seed_example

Uses the same publication and discussion services as real users. Refuses to
run in production mode. Running it again changes nothing.
"""

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from discussion import services as discussion
from research import services
from research.models import Discovery
from synthetic_example.data import ANALYSIS_SCRIPT, outcomes_csv

AUTHOR = "synthetic-example"
READER = "synthetic-reader"
INSIGHT = (
    "Synthetic example: per-query Recall@1 favors model A (83% vs 80%), but weighting "
    "common and rare queries equally reverses the order (A 55%, B 80%)."
)


class Command(BaseCommand):
    help = "Publish the labeled synthetic example discovery (development only, idempotent)."

    def handle(self, *args, **options):
        if settings.PROOF_MODE == "production":
            raise CommandError("seed_example is development-only and refuses to run in production mode.")

        author, _ = User.objects.get_or_create(
            username=AUTHOR,
            defaults={
                "display_name": "Synthetic example",
                "bio": "Synthetic example account. Its content is generated for demonstration and is not real research.",
                "is_synthetic": True,
            },
        )
        if author.has_usable_password():
            author.set_unusable_password()
            author.save(update_fields=["password"])

        existing = Discovery.objects.filter(owner=author).first()
        if existing:
            self.stdout.write(f"Synthetic example already present: {existing.get_absolute_url()}")
            return

        with transaction.atomic():
            draft = services.new_draft(author)
            data = draft.materials.get(role="data")
            code = draft.materials.get(role="code")
            services.attach_upload(draft, data, ContentFile(outcomes_csv(), name="outcomes.csv"))
            services.attach_upload(draft, code, ContentFile(ANALYSIS_SCRIPT.encode(), name="analyze.py"))
            draft.refresh_from_db()
            draft = services.save_draft(
                draft,
                {
                    "insight": INSIGHT,
                    "title": "Synthetic example: an aggregation choice flips a retrieval comparison",
                    "conditions": (
                        "Synthetic example. 100 generated retrieval queries: 90 common and 10 rare. Each row records "
                        "whether model A and model B ranked the correct item first. The observations were generated "
                        "by a script without any trained models."
                    ),
                    "verification": (
                        "Run `python analyze.py outcomes.csv`. It prints per-query Recall@1 (A 83%, B 80%) and the "
                        "mean over the two groups (A 55%, B 80%). Counts per group are in the CSV."
                    ),
                    "tags_text": "synthetic-example, retrieval, evaluation",
                    "weights_policy": "none",
                    "weights_none_reason": "Synthetic example: outcomes were generated directly, not produced by trained models.",
                    f"m-{data.pk}-label": "Synthetic per-query outcomes",
                    f"m-{data.pk}-caption": "100 rows: query_id, group (common/rare), model_a_hit, model_b_hit (0/1).",
                    f"m-{data.pk}-source": "file",
                    f"m-{code.pk}-label": "Analysis script (standard library only)",
                    f"m-{code.pk}-source": "file",
                },
                draft.revision,
            )
            version = services.publish_draft(draft, expected_revision=draft.revision, confirmed=True)

            reader, _ = User.objects.get_or_create(
                username=READER,
                defaults={
                    "display_name": "Synthetic reader",
                    "is_synthetic": True,
                    "bio": "Synthetic example account used for demonstration discussion.",
                },
            )
            if reader.has_usable_password():
                reader.set_unusable_password()
                reader.save(update_fields=["password"])
            thread = discussion.start_thread(
                version=version,
                author=reader,
                kind="question",
                body="Synthetic example: if rare queries are about 10% of real traffic, which weighting matches deployment?",
                material_id=version.materials.get(role="data").pk,
            )
            discussion.add_reply(
                thread=thread,
                author=author,
                body="Synthetic example: per-query weighting mirrors that traffic mix; equal weighting shows the rare-query gap.",
            )

        self.stdout.write(self.style.SUCCESS(f"Published synthetic example at {version.discovery.get_absolute_url()}"))
