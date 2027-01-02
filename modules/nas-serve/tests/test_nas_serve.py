"""nas-serve against a fake tailscale: what it adds, repairs and leaves alone.

Run with `mise run test-nas`. Needs jq; touches nothing outside a temp dir.
"""
import copy
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

FILES = pathlib.Path(__file__).resolve().parent.parent / "files"
WANT = json.loads((FILES / "serve.json").read_text())

# Behaves like `tailscale serve --service` on the NAS's version: sets one
# handler, keeps the others, advertises the Service. Logs what changes state.
FAKE = """#!%s -I
import json, os, sys
state = os.environ["FAKE_STATE"]
s = json.load(open(state))
a = sys.argv[1:]
if a == ["serve", "status", "--json"]:
    print(json.dumps(s["serve"])); sys.exit()
if a == ["debug", "prefs"]:
    print(json.dumps({"AdvertiseServices": s["adv"]})); sys.exit()
s["log"].append(a)
if a[:2] == ["serve", "advertise"]:
    s["adv"].append(a[2])
else:
    assert a[0] == "serve", a
    opts = dict(x[2:].split("=", 1) for x in a[1:] if "=" in x and x.startswith("--"))
    target, svc = a[-1], opts["service"]
    conf = s["serve"].setdefault("Services", {}).setdefault(svc, {})
    if "tcp" in opts:
        conf.setdefault("TCP", {})[opts["tcp"]] = {"TCPForward": target.removeprefix("tcp://")}
    else:
        conf.setdefault("TCP", {})[opts["https"]] = {"HTTPS": True}
        host = svc.removeprefix("svc:") + ".sphinx-map.ts.net:" + opts["https"]
        web = conf.setdefault("Web", {}).setdefault(host, {"Handlers": {}})
        web["Handlers"][opts.get("set-path", "/")] = {"Proxy": target}
    if svc not in s["adv"]:
        s["adv"].append(svc)
json.dump(s, open(state, "w"))
""" % sys.executable


class NasServe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        fake = self.dir / "tailscale"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        # The script puts the system's directories first; the test's go before them.
        script = (FILES / "nas-serve").read_text()
        old = "export PATH=/usr/local/bin:"
        assert old in script
        self.script = self.dir / "nas-serve"
        self.script.write_text(script.replace(old, f"export PATH={self.dir}:/usr/local/bin:"))

    def state(self, serve, adv=None):
        adv = sorted(WANT["Services"]) if adv is None else adv
        (self.dir / "state").write_text(json.dumps({"serve": serve, "adv": adv, "log": []}))

    def read(self):
        return json.loads((self.dir / "state").read_text())

    def run_it(self, cmd):
        env = {**os.environ, "FAKE_STATE": str(self.dir / "state")}
        return subprocess.run(["sh", self.script, cmd, FILES / "serve.json"], env=env, capture_output=True, text=True)

    def assert_applies(self):
        self.assertEqual(self.run_it("check").returncode, 1)
        r = self.run_it("apply")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.run_it("check").returncode, 0)

    def test_as_it_should_be_changes_nothing(self):
        self.state(WANT)
        self.assertEqual(self.run_it("check").returncode, 0)
        self.assertEqual(self.run_it("extras").returncode, 0)
        self.assertEqual(self.run_it("apply").returncode, 0)
        self.assertEqual(self.read()["log"], [])

    def test_rebuilds_everything_after_a_reinstall(self):
        self.state({}, [])
        self.assert_applies()
        self.assertEqual(self.read()["serve"], WANT)
        self.assertEqual(sorted(self.read()["adv"]), sorted(WANT["Services"]))

    def test_lost_needle_paths_come_back_alone(self):
        serve = copy.deepcopy(WANT)
        handlers = serve["Services"]["svc:needle"]["Web"]["needle.sphinx-map.ts.net:443"]["Handlers"]
        for path in ("/rest", "/api", "/auth", "/app", "/share"):
            del handlers[path]
        self.state(serve)
        self.assert_applies()
        self.assertEqual(self.read()["serve"], WANT)
        self.assertEqual(len(self.read()["log"]), 5)

    def test_wrong_target_is_repaired(self):
        serve = copy.deepcopy(WANT)
        serve["Services"]["svc:nfs"]["TCP"]["2049"]["TCPForward"] = "localhost:2049"
        self.state(serve)
        self.assert_applies()
        self.assertEqual(self.read()["serve"], WANT)

    def test_lost_advertisement_comes_back(self):
        self.state(WANT, [s for s in WANT["Services"] if s != "svc:nas"])
        self.assert_applies()
        self.assertEqual(self.read()["log"], [["serve", "advertise", "svc:nas"]])

    def test_extra_service_is_reported_and_kept(self):
        serve = copy.deepcopy(WANT)
        serve["Services"]["svc:new"] = {"TCP": {"22": {"TCPForward": "localhost:22"}}}
        self.state(serve)
        self.assertEqual(self.run_it("check").returncode, 0)
        r = self.run_it("extras")
        self.assertEqual(r.returncode, 1)
        self.assertIn("svc:new tcp 22", r.stdout)
        self.assertEqual(self.run_it("apply").returncode, 0)
        self.assertEqual(self.read()["serve"], serve)

    def test_tailscale_down_fails_and_changes_nothing(self):
        self.state(WANT)
        (self.dir / "tailscale").write_text("#!/bin/sh\nexit 1\n")
        self.assertNotEqual(self.run_it("check").returncode, 0)
        self.assertNotEqual(self.run_it("apply").returncode, 0)


if __name__ == "__main__":
    unittest.main()
