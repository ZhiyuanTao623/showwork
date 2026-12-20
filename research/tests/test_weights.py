"""The weights policy is one function; every branch is tested here."""

from dataclasses import dataclass, field
from uuid import uuid4

from django.test import SimpleTestCase

from research.weights import RELEVANT_FIELDS, WeightsPolicy, prune_irrelevant, validate_weights


@dataclass
class FakeMaterial:
    url: str = ""
    revision: str = ""
    upload: bool = False
    blank: bool = False
    id: object = field(default_factory=uuid4)

    @property
    def is_upload(self):
        return self.upload

    @property
    def is_blank(self):
        return self.blank


class WeightsPolicyTest(SimpleTestCase):
    def test_policy_must_be_chosen(self):
        self.assertIn("weights_policy", validate_weights({}))
        self.assertIn("weights_policy", validate_weights({"weights_policy": "bogus"}))

    # New or fine-tuned model ------------------------------------------------

    def test_new_requires_a_checkpoint(self):
        errors = validate_weights({"weights_policy": "new"}, [])
        self.assertIn("weights_materials", errors)
        errors = validate_weights({"weights_policy": "new"}, [FakeMaterial(blank=True)])
        self.assertIn("weights_materials", errors)

    def test_new_with_uploaded_checkpoint_is_valid(self):
        self.assertEqual(validate_weights({"weights_policy": "new"}, [FakeMaterial(upload=True)]), {})

    def test_new_link_requires_revision(self):
        link = FakeMaterial(url="https://example.org/ckpt")
        errors = validate_weights({"weights_policy": "new"}, [link])
        self.assertEqual(list(errors), [f"material:{link.id}:revision"])
        link.revision = "abc123"
        self.assertEqual(validate_weights({"weights_policy": "new"}, [link]), {})

    def test_new_adapter_requires_base_model(self):
        fields = {"weights_policy": "new", "weights_is_adapter": True}
        ckpt = [FakeMaterial(upload=True)]
        self.assertIn("weights_base_model", validate_weights(fields, ckpt))
        fields["weights_base_model"] = "org/base@v1"
        self.assertEqual(validate_weights(fields, ckpt), {})

    # Existing public model --------------------------------------------------

    def test_existing_requires_id_revision_and_https_link(self):
        errors = validate_weights({"weights_policy": "existing"})
        self.assertEqual(set(errors), {"weights_model_id", "weights_revision", "weights_url"})
        fields = {
            "weights_policy": "existing",
            "weights_model_id": "org/model",
            "weights_revision": "main@1a2b3c",
            "weights_url": "http://example.org/model",
        }
        self.assertEqual(set(validate_weights(fields)), {"weights_url"})
        fields["weights_url"] = "https://example.org/model"
        self.assertEqual(validate_weights(fields), {})

    def test_existing_does_not_require_reupload(self):
        fields = {
            "weights_policy": "existing",
            "weights_model_id": "org/model",
            "weights_revision": "v1",
            "weights_url": "https://example.org/model",
        }
        self.assertEqual(validate_weights(fields, []), {})

    # Closed or restricted model ---------------------------------------------

    def test_restricted_requires_all_declarations(self):
        errors = validate_weights({"weights_policy": "restricted"})
        self.assertEqual(set(errors), {"weights_model_id", "weights_revision", "weights_access", "weights_restriction"})
        fields = {
            "weights_policy": "restricted",
            "weights_model_id": "vendor-large",
            "weights_revision": "2026-11-01",
            "weights_access": "Vendor API",
            "weights_restriction": "Proprietary",
        }
        self.assertEqual(validate_weights(fields), {})

    def test_whitespace_only_values_do_not_count(self):
        fields = {"weights_policy": "restricted", "weights_model_id": "   ", "weights_revision": "\n"}
        self.assertIn("weights_model_id", validate_weights(fields))

    # No model involved ------------------------------------------------------

    def test_none_requires_reason(self):
        self.assertEqual(set(validate_weights({"weights_policy": "none"})), {"weights_none_reason"})
        self.assertEqual(validate_weights({"weights_policy": "none", "weights_none_reason": "Statistics only"}), {})

    def test_every_policy_has_a_branch(self):
        self.assertEqual(set(RELEVANT_FIELDS), set(WeightsPolicy.values))

    def test_prune_keeps_only_relevant_fields(self):
        class Content:
            weights_policy = "none"
            weights_model_id = "leftover"
            weights_revision = "leftover"
            weights_url = "https://x"
            weights_is_adapter = True
            weights_base_model = "leftover"
            weights_access = "leftover"
            weights_restriction = "leftover"
            weights_none_reason = "keep me"

        content = Content()
        prune_irrelevant(content)
        self.assertEqual(content.weights_none_reason, "keep me")
        self.assertEqual(content.weights_model_id, "")
        self.assertFalse(content.weights_is_adapter)
