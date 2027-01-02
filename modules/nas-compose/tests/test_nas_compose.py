"""nas-compose against a fake docker: when it acts, and on what.

Run with `mise run test-nas`. Touches nothing outside a temp dir.
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "files" / "nas-compose"

FAKE = """#!/bin/sh
case "$*" in
"compose --dry-run "*) cat "$FAKE/dry-run"; exit "$(cat "$FAKE/rc")" ;;
"compose ps -q "*) echo abc ;;
"inspect "*) cat "$FAKE/started" ;;
*) echo "$*" >> "$FAKE/log" ;;
esac
"""
RUNNING = " DRY-RUN MODE -  Container app  Running \n"


class NasCompose(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        (self.dir / "docker").write_text(FAKE)
        (self.dir / "docker").chmod(0o755)
        text = SCRIPT.read_text()
        old = "export PATH=/usr/local/bin:"
        assert old in text
        (self.dir / "nas-compose").write_text(text.replace(old, f"export PATH={self.dir}:/usr/local/bin:"))
        (self.dir / "app.conf").write_text("x")
        os.utime(self.dir / "app.conf", (1_700_000_000, 1_700_000_000))    # 2023-11-14
        self.world(RUNNING)

    def world(self, dry_run, rc=0, started="2026-12-31T12:00:00.123456789Z"):
        (self.dir / "dry-run").write_text(dry_run)
        (self.dir / "rc").write_text(str(rc))
        (self.dir / "started").write_text(started + "\n")

    def run_it(self, cmd):
        env = {**os.environ, "FAKE": str(self.dir)}
        return subprocess.run(["sh", self.dir / "nas-compose", cmd, self.dir, "app.conf:app"],
                              env=env, capture_output=True, text=True)

    def log(self):
        path = self.dir / "log"
        return path.read_text().splitlines() if path.exists() else []

    def test_everything_running_is_converged(self):
        r = self.run_it("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_recreate_start_and_orphan_are_not(self):
        for line in ("Container app  Recreate", "Container app  Starting", "Container old  Stopping"):
            self.world(RUNNING + f" DRY-RUN MODE -  {line} \n")
            self.assertEqual(self.run_it("check").returncode, 1, line)

    def test_failing_dry_run_is_not(self):
        self.world("cannot connect to the Docker daemon\n", rc=1)
        self.assertEqual(self.run_it("check").returncode, 1)

    def test_newer_mounted_file_is_not_and_recreates_its_service(self):
        self.world(RUNNING, started="2020-01-01T00:00:00.5Z")
        r = self.run_it("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("old mounted file: app", r.stdout)
        self.assertEqual(self.run_it("up").returncode, 0)
        self.assertRegex(self.log()[-1], r"--no-deps --force-recreate .* app$")

    def test_unreadable_start_time_fails_instead_of_passing(self):
        self.world(RUNNING, started="nonsense")
        self.assertNotEqual(self.run_it("check").returncode, 0)

    def test_up_without_stale_files_recreates_nothing_by_force(self):
        self.assertEqual(self.run_it("up").returncode, 0)
        self.assertEqual(len(self.log()), 2, self.log())    # config, up
        self.assertNotIn("--force-recreate", " ".join(self.log()))


if __name__ == "__main__":
    unittest.main()
