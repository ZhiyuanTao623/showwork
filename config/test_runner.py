"""Test runner that isolates uploaded files in a throwaway directory."""

import shutil
import tempfile

from django.conf import settings
from django.test.runner import DiscoverRunner
from django.test.utils import override_settings


class ProofTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._media_dir = tempfile.mkdtemp(prefix="proof-test-media-")
        storages = {**settings.STORAGES}
        for alias in ("default", "private"):
            storages[alias] = {
                **storages[alias],
                "OPTIONS": {**storages[alias]["OPTIONS"], "location": self._media_dir},
            }
        self._override = override_settings(
            STORAGES=storages,
            PROOF_MEDIA_ROOT=self._media_dir,
            PROOF_RATELIMIT_ENABLED=False,
        )
        self._override.enable()

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        shutil.rmtree(self._media_dir, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
