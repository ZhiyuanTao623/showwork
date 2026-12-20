from django.apps import AppConfig


class SyntheticExampleConfig(AppConfig):
    """Optional, development-only example. Installed only with PROOF_EXAMPLE_ENABLED=true."""

    name = "synthetic_example"
    verbose_name = "Synthetic example (optional)"

    def ready(self):
        from research import viewers
        from synthetic_example.viewer import VIEWER

        viewers.register(VIEWER)
