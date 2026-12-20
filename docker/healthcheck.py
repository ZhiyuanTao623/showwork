"""Container health check: GET /healthz as if through the HTTPS proxy.

Uses the first allowed host so Django's host validation and HTTPS redirect
behave exactly as they do for real traffic.
"""

import os
import sys
import urllib.request

host = (os.environ.get("PROOF_ALLOWED_HOSTS") or "localhost").split(",")[0].strip().lstrip(".") or "localhost"
request = urllib.request.Request(
    "http://127.0.0.1:8000/healthz",
    headers={"Host": host, "X-Forwarded-Proto": "https"},
)
try:
    with urllib.request.urlopen(request, timeout=4) as response:  # noqa: S310 - fixed local URL
        sys.exit(0 if response.status == 200 else 1)
except Exception as exc:  # noqa: BLE001
    print(f"unhealthy: {exc}", file=sys.stderr)
    sys.exit(1)
