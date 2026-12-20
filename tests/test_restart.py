"""Persistence across a real application restart (acceptance item 5).

Runs the app as a separate process with its own database file and media
directory, publishes and discusses through plain HTML forms (no JavaScript),
stops the process, starts a new one on the same data and checks that records,
downloads, comments and sessions survived.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from django.conf import settings
from django.test import SimpleTestCase, tag

PASSWORD = "a-long-test-passphrase-42"
INSIGHT = "Tap water boils 0.6 °C lower at the lab on the 9th floor than in the basement."
DATA = b"floor,boiling_point_c\nB1,99.97\n9,99.38\n"


class Session:
    """A cookie-keeping HTTP client that submits forms like a browser without JS."""

    def __init__(self, base: str):
        self.base = base
        self.jar = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.jar))

    def csrf(self) -> str:
        return next(c.value for c in self.jar if c.name == "csrftoken")

    def request(self, method: str, path: str, data: bytes | None = None, headers: dict | None = None):
        req = Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with self.opener.open(req, timeout=20) as resp:
                return resp.status, resp.geturl(), resp.read()
        except HTTPError as exc:
            return exc.code, exc.geturl(), exc.read()

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, fields: dict, files: dict | None = None):
        fields = {"csrfmiddlewaretoken": self.csrf(), **fields}
        if not files:
            body = urlencode(fields).encode()
            return self.request("POST", path, body, {"Content-Type": "application/x-www-form-urlencoded"})
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, (filename, content) in files.items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n".encode()
                + content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        return self.request(
            "POST", path, b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        )


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@tag("slow")
class RestartPersistenceTest(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="proof-restart-"))
        self.env = {
            **os.environ,
            "PROOF_MODE": "development",
            "DATABASE_URL": "sqlite:///" + (self.tmp / "db.sqlite3").as_posix(),
            "PROOF_MEDIA_ROOT": str(self.tmp / "media"),
            "PROOF_VAR_DIR": str(self.tmp),
            "PROOF_RATELIMIT_ENABLED": "false",
            "PROOF_EXAMPLE_ENABLED": "false",
            "PYTHONUNBUFFERED": "1",
        }
        self.env.pop("DJANGO_SETTINGS_MODULE", None)
        subprocess.run(
            [sys.executable, "manage.py", "migrate", "--noinput", "-v", "0"],
            cwd=settings.BASE_DIR,
            env=self.env,
            check=True,
        )
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = None

    def tearDown(self):
        self.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self):
        log = open(self.tmp / "server.log", "ab")  # noqa: SIM115 - closed with the process
        self.proc = subprocess.Popen(
            [sys.executable, "manage.py", "runserver", "--noreload", f"127.0.0.1:{self.port}"],
            cwd=settings.BASE_DIR,
            env=self.env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        self.proc._log = log
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                status, _, _ = Session(self.base).get("/healthz")
                if status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.3)
        self.fail("server did not start: " + (self.tmp / "server.log").read_text(errors="replace")[-2000:])

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=20)
        if self.proc:
            self.proc._log.close()
        self.proc = None

    def signup(self, handle: str) -> Session:
        session = Session(self.base)
        session.get("/signup/")
        status, url, _ = session.post(
            "/signup/", {"username": handle, "password1": PASSWORD, "password2": PASSWORD, "display_name": ""}
        )
        self.assertTrue(url.endswith("/me/"), url)
        return session

    def test_records_downloads_and_comments_survive_restart(self):
        self.start()
        alice = self.signup("alice")
        status, draft_url, html = alice.get("/new/")
        self.assertEqual(status, 200)
        page = html.decode()
        draft_path = draft_url.replace(self.base, "")
        data_id, code_id = re.findall(r'name="m-([0-9a-f-]{36})-label"', page)[:2]
        revision = re.search(r'name="revision" value="(\d+)"', page).group(1)

        status, _, html = alice.post(
            draft_path,
            {
                "revision": revision,
                "action": "save",
                "insight": INSIGHT,
                "conditions": "Same kettle, same thermometer, three readings each.",
                "verification": "Compare the two rows of boiling.csv.",
                "weights_policy": "none",
                "weights_none_reason": "Direct measurement.",
                f"m-{data_id}-source": "file",
                f"m-{data_id}-label": "Boiling points",
                f"m-{code_id}-source": "link",
                f"m-{code_id}-url": "https://example.org/kettle-logger",
                f"m-{code_id}-revision": "v1.0.0",
                f"m-{code_id}-label": "Logger",
            },
            files={f"m-{data_id}-file": ("boiling.csv", DATA)},
        )
        self.assertEqual(status, 200)
        self.assertIn("boiling.csv", html.decode())

        status, _, html = alice.get(draft_path + "publish/")
        revision = re.search(r'name="revision" value="(\d+)"', html.decode()).group(1)
        status, discovery_url, html = alice.post(draft_path + "publish/", {"revision": revision, "confirm": "on"})
        self.assertEqual(status, 200, html.decode()[:2000])
        discovery_path = re.search(r"/d/[a-z0-9]+/", discovery_url).group(0)
        file_path = re.search(rf'href="({discovery_path}v/1/files/[0-9a-f-]+/)"', html.decode()).group(1)

        bob = self.signup("bob")
        status, _, html = bob.post(
            discovery_path + "v/1/threads/", {"kind": "question", "body": "Was the thermometer recalibrated?"}
        )
        self.assertIn("Was the thermometer recalibrated?", html.decode())

        # Restart: a brand-new process on the same database and media directory.
        self.stop()
        self.start()

        anonymous = Session(self.base)
        status, _, html = anonymous.get(discovery_path)
        self.assertEqual(status, 200)
        text = html.decode()
        self.assertIn("Tap water boils 0.6 °C lower", text)
        self.assertIn("Was the thermometer recalibrated?", text)
        self.assertEqual(anonymous.get(file_path)[2], DATA)
        self.assertIn("Tap water boils", anonymous.get("/?q=boils")[2].decode())
        # Sessions are stored in the database, so Alice is still signed in.
        status, _, html = alice.get("/me/")
        self.assertIn("@bob posted a question", html.decode())
