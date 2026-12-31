"""unifi-site against a fake unifi: it must write only when the diff says 2."""

import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).parent.parent / "files" / "unifi-site.sh"
FAKE_UNIFI = """#!/bin/sh
echo "$1 $*" >> "$LOG"
case "$1" in diff) exit "$DIFF_EXIT" ;; apply) exit "$APPLY_EXIT" ;; esac
"""
# macOS has no timeout(1).
FAKE_TIMEOUT = '#!/bin/sh\nshift\nexec "$@"\n'


class UnifiSite(unittest.TestCase):
    def run_script(self, command, diff_exit, apply_exit=0, key=True):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            for name, body in (("unifi", FAKE_UNIFI), ("timeout", FAKE_TIMEOUT)):
                (tmp / name).write_text(body)
                (tmp / name).chmod(0o755)
            if key:
                (tmp / "key").write_text("not-a-key\n")
            log = tmp / "log"
            log.touch()
            result = subprocess.run(
                ["sh", str(SCRIPT), command],
                env={
                    "PATH": f"{tmp}:{os.environ['PATH']}",
                    "LOG": str(log),
                    "DIFF_EXIT": str(diff_exit),
                    "APPLY_EXIT": str(apply_exit),
                    "UNIFI_SITE_DIR": str(tmp),
                    "UNIFI_SITE_KEY": str(tmp / "key"),
                    "UNIFI_SITE_HOME": str(tmp),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text().splitlines()
            return result.returncode, [c for c in calls if c.startswith("apply")]

    def test_apply_writes_only_on_differences(self):
        self.assertEqual(self.run_script("apply", 0), (0, []))
        self.assertEqual(self.run_script("apply", 1), (1, []))
        self.assertEqual(self.run_script("apply", 124), (1, []))
        code, applied = self.run_script("apply", 2)
        self.assertEqual((code, len(applied)), (0, 1))
        self.assertIn("--yes", applied[0])
        self.assertNotIn("--prune", applied[0])

    def test_a_refused_apply_fails(self):
        self.assertNotEqual(self.run_script("apply", 2, apply_exit=1)[0], 0)

    def test_drifted_is_true_only_for_differences(self):
        for diff_exit, expected in ((0, 1), (1, 1), (2, 0), (124, 1)):
            self.assertEqual(self.run_script("drifted", diff_exit), (expected, []))

    def test_check_passes_only_in_sync(self):
        for diff_exit, expected in ((0, 0), (1, 1), (2, 1), (124, 1)):
            self.assertEqual(self.run_script("check", diff_exit), (expected, []))

    def test_no_key_no_calls(self):
        self.assertEqual(self.run_script("apply", 2, key=False), (1, []))


if __name__ == "__main__":
    unittest.main()
