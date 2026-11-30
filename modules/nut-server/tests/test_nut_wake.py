#!/usr/bin/env python3
"""Simulates nut-wake's state machine (modules/nut-server/files/nut-wake.py)
through power cuts, with a fake UPS, UniFi and ping: nothing touches the
network. `mise run test-nut-wake`; CI runs it on every push.

Each scenario prints "<n> ok: ..."; a failed assertion exits non-zero.
nut-wake logs its decisions to stderr while this runs.
"""
import importlib.util, importlib.machinery, sys, json, os, tempfile

sys.dont_write_bytecode = True    # no __pycache__ next to the module's files
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "files", "nut-wake.py")
loader = importlib.machinery.SourceFileLoader("nw", path)
spec = importlib.util.spec_from_loader("nw", loader)
nw = importlib.util.module_from_spec(spec)
loader.exec_module(nw)

CFG = {"ups": "ups", "upstream": "x", "unifi_cli": "/bin/false", "unifi_config": "/dev/null", "wol_broadcast": "192.168.0.255",
       "seen_window": 120, "settle": 120, "retry": 300, "attempts": 2, "max_restore": 1800, "max_event": 43200,
       "hosts": [{"name": "a", "mac": "aa:00:00:00:00:01", "wake": "poe"},
                 {"name": "b", "mac": "aa:00:00:00:00:02", "wake": "poe"},
                 {"name": "off", "mac": "aa:00:00:00:00:03", "wake": "poe"},
                 {"name": "nuc", "mac": "aa:00:00:00:00:04", "wake": "wol"}]}


class World:
    def __init__(self):
        self.up = {"a": True, "b": True, "off": False, "nuc": True}
        self.ping_ok = {}          # ip -> override
        self.unifi_ok = True
        self.cycled, self.packets = [], []
        self.revive_on_wake = True


W = World()
IP = {"a": "10.0.0.1", "b": "10.0.0.2", "off": "10.0.0.3", "nuc": "10.0.0.4"}


class FakeUnifi:
    def ports_by_mac(self):
        if not W.unifi_ok:
            raise nw.UnifiError("down")
        out = {}
        for i, h in enumerate(CFG["hosts"]):
            n = h["name"]
            out[h["mac"]] = {"switch_mac": "sw", "switch_name": "SW", "port_idx": i + 1, "up": W.up[n],
                             "connected": W.up[n], "ip": IP[n], "last_seen": 1,
                             "port_poe": h["wake"] == "poe", "poe_enable": h["wake"] == "poe"}
        return out

    def power_cycle(self, sw, idx):
        if not W.unifi_ok:
            raise nw.UnifiError("down")
        n = CFG["hosts"][idx - 1]["name"]
        W.cycled.append(n)
        if W.revive_on_wake:
            W.up[n] = True


def fake_ping_all(ips):
    rev = {v: k for k, v in IP.items()}
    return {ip: W.ping_ok.get(ip, W.up[rev[ip]]) for ip in ips}


def fake_magic(mac, bc):
    n = [h["name"] for h in CFG["hosts"] if h["mac"] == mac][0]
    W.packets.append(n)
    if W.revive_on_wake:
        W.up[n] = True


nw.ping_all = fake_ping_all
nw.magic_packet = fake_magic
U = FakeUnifi()


def run(state, flags, t):
    return nw.step(CFG, U, state, flags, t)


def fresh():
    global W
    W = World()
    return nw.load_state("/nonexistent")


OL, OB = {"OL"}, {"OB", "DISCHRG"}

# 1. Short outage < 60 s: hosts never power off, nothing gets cycled.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); run(s, OB, 115); run(s, OL, 130)
for t in range(130, 400, 15): run(s, OL, t)
assert W.cycled == [] and W.packets == [], (W.cycled, W.packets)
assert s["phase"] == "idle" and s["last_event"]["gave_up"] == [], s
print("1 ok: short outage, nothing woken")

# 2. Outage > 60 s, early hosts halt, mains back: a, b, nuc woken; 'off' not.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100)
assert sorted(s["event"]["hosts"]) == ["a", "b", "nuc"], s["event"]
W.up.update(a=False, b=False, nuc=False)
for t in range(115, 400, 15): run(s, OB, t)
run(s, OL, 400)
for t in range(415, 515, 15): run(s, OL, t)
assert W.cycled == [], "woke before settle"
for t in range(520, 700, 15): run(s, OL, t)
assert sorted(W.cycled) == ["a", "b"] and W.packets == ["nuc"], (W.cycled, W.packets)
assert s["phase"] == "idle" and s["last_event"]["gave_up"] == []
print("2 ok: halted hosts woken after settle, the host that was off stays off")

# 3. A host that doesn't come back: 2 attempts, 300 s apart, then gave up; metric.
s = fresh()
W.revive_on_wake = False
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); W.up.update(a=False); run(s, OL, 200)
for t in range(215, 1200, 15): run(s, OL, t)
assert W.cycled == ["a", "a"], W.cycled
assert s["phase"] == "idle" and s["last_event"]["gave_up"] == ["a"], s.get("last_event")
d = tempfile.mkdtemp()
seen, ok = run(s, OL, 1215)
nw.write_metrics(os.path.join(d, "m.prom"), CFG, s, seen, True, ok, 1215)
prom = open(os.path.join(d, "m.prom")).read()
assert 'nut_wake_host_gave_up{host="a"} 1.0' in prom and 'nut_wake_attempts_total{host="a",method="poe"} 2.0' in prom, prom
W.up["a"] = True
seen, ok = run(s, OL, 1230)
nw.write_metrics(os.path.join(d, "m.prom"), CFG, s, seen, True, ok, 1230)
assert "nut_wake_host_gave_up{" not in open(os.path.join(d, "m.prom")).read()
print("3 ok: gives up after 2 tries, metric set, clears when the host is back")

# 4. UniFi says down but the host answers ping: never cut.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); run(s, OL, 200)
W.up["a"] = False; W.ping_ok[IP["a"]] = True
for t in range(215, 700, 15): run(s, OL, t)
assert W.cycled == [], W.cycled
print("4 ok: a host that answers ping is never power-cycled")

# 5. Mains flap: OB, OL, OB again before settle, then OL: woken once, after the last OL + settle.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); W.up.update(a=False)
run(s, OL, 200); run(s, OL, 260); run(s, OB, 300); run(s, OB, 400); run(s, OL, 500)
run(s, OL, 600)
assert W.cycled == [], "woke during flap settle"
run(s, OL, 625)
assert W.cycled == ["a"], W.cycled
print("5 ok: a flapping mains restarts the settle time")

# 6. UPS unreadable: nothing happens, the event waits.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); W.up.update(a=False)
for t in range(115, 800, 15): run(s, None, t)
assert s["phase"] == "on-battery" and W.cycled == []
print("6 ok: no UPS status, no action")

# 7. UniFi down at wake time: PoE wake fails (logged, counted), WoL still sent.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100); W.up.update(a=False, nuc=False); run(s, OL, 200)
W.unifi_ok = False
for t in range(215, 400, 15): run(s, OL, t)
assert W.packets == ["nuc"] and W.cycled == [], (W.packets, W.cycled)
assert s["totals"].get("failed/a", 0) >= 1, s["totals"]
print("7 ok: without UniFi the PoE wake fails loudly and WoL still goes out")

# 8. Stale event from a state file (isa off for a day): dropped.
s = fresh()
for t in range(0, 100, 15): run(s, OL, t)
run(s, OB, 100)
run(s, OB, 100 + 43201)
assert s["phase"] == "idle"
print("8 ok: a stale on-battery event is forgotten")

# 9. The unifi-cli wrapper against a fake binary: the port map it builds from
# `clients get` and `ports get`, the power-cycle command it runs, the key in
# the environment, and a failing unifi-cli as a UnifiError.
with tempfile.TemporaryDirectory() as d:
    fake = os.path.join(d, "unifi")
    with open(fake, "w") as f:
        f.write(r"""#!/bin/sh
printf '%s\n' "$*|$UNIFI_API_KEY|$UNIFI_CONFIG" >> "$HOME/calls"
case "$1 $2" in
  "clients get") echo '[{"mac":"AA:00:00:00:00:01","ip":"10.0.0.1","online":true,"uplinkDeviceName":"Lab-TOR","uplinkDeviceMac":"D8:B3:00:00:00:01","uplinkPortIdx":3},
                      {"mac":"aa:00:00:00:00:09","online":true}]' ;;
  "ports get")   echo '[{"idx":3,"up":true,"poeCapable":true,"poeMode":"auto"},{"idx":4,"up":false,"poeCapable":true,"poeMode":"off"}]' ;;
  "ports poe")   [ "$4" = 7 ] && { echo "HTTP 422: Port is not supplying power" >&2; exit 1; }; echo ok ;;
esac
""")
    os.chmod(fake, 0o755)
    u = nw.Unifi(fake, "/etc/nut-wake/unifi.yaml", "k3y", d)
    m = u.ports_by_mac()
    assert list(m) == ["aa:00:00:00:00:01"], m
    p = m["aa:00:00:00:00:01"]
    assert (p["switch_name"], p["port_idx"], p["up"], p["connected"], p["port_poe"], p["poe_enable"], p["ip"]) == \
        ("Lab-TOR", 3, True, True, True, True, "10.0.0.1"), p
    u.power_cycle("Lab-TOR", 3)
    try:
        u.power_cycle("Lab-TOR", 7)
        raise AssertionError("no UnifiError")
    except nw.UnifiError as e:
        assert "422" in str(e), e
    calls = open(os.path.join(d, "calls")).read().splitlines()
    assert calls[0] == "clients get --wired --output json|k3y|/etc/nut-wake/unifi.yaml", calls
    assert calls[1].startswith("ports get Lab-TOR --output json|"), calls
    assert calls[2].startswith("ports poe Lab-TOR 3 cycle --yes|k3y|"), calls
print("9 ok: the unifi-cli wrapper maps ports, power-cycles and reports failures")
print("all ok")
