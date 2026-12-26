"""The downloadable file is the tested build and has no runtime dependencies."""
try:
    from . import isolate  # noqa: F401
except ImportError:
    import isolate  # noqa: F401

import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from unittest import mock

from kimeru import tryout
from tools import build_offline

ROOT = Path(__file__).resolve().parents[1]


class OfflineTest(unittest.TestCase):
    def test_distributed_copy_is_current_and_independent_of_credentials(self):
        attempts = []
        env = {"KIMERU_BACKEND": "jev", "KIMERU_WRITER": "cmd", "KIMERU_EXECUTE": "teams.reply",
               "KIMERU_ADO_ORG": "example.invalid", "KIMERU_WRITER_CMD": "fixture-never-start-this",
               "TYPESAFE_API_KEY": "synthetic-never-display"}
        with mock.patch.dict(os.environ, env), tryout.sealed(attempts):
            html = build_offline.render()
        self.assertEqual(attempts, [])
        self.assertEqual(html, build_offline.TARGET.read_text(encoding="utf-8"),
                         "Regenerate with python tools/build_offline.py")
        self.assertNotIn("fixture-never-start-this", html)
        self.assertNotIn("synthetic-never-display", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotRegex(html, r"(?i)<(?:script|img|link|iframe|object|form)\b[^>]*\s(?:src|href|action|data)\s*=")
        self.assertNotRegex(html, r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval|localStorage|"
                                  r"sessionStorage|indexedDB|XMLHttpRequest|sendBeacon|WebSocket|fetch)\b")
        for tag in ("script", "style"):
            blocks = re.findall(r"<" + tag + r">(.*?)</" + tag + ">", html, re.S)
            self.assertEqual(len(blocks), 1)
            self.assertIn(f"{tag}-src 'sha256-{build_offline._digest(blocks[0])}'", html)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for notebook state tests")
    def test_notebook(self):
        result = subprocess.run(["node", "tests/offline_notebook.cjs"], cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for offline logic tests")
    def test_revision_and_export_boundaries(self):
        for script in ("offline_revisions.cjs", "offline_exports.cjs"):
            with self.subTest(script=script):
                result = subprocess.run(["node", "tests/" + script], cwd=ROOT, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, encoding="utf-8", timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
