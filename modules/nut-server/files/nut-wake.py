#!/usr/bin/python3 -I
# Managed by Buckle. Local changes will be overwritten.
"""Wake the hosts that shut down early, once the mains are back.

The early hosts (nut-client, affinity early) power off 60 s after the UPS goes
on battery. If the mains come back before the battery is flat, the UPS never
drops its outlets and they stay off: nothing powers them on again. A Pi can't
do Wake-on-LAN, but every early Pi is powered over PoE, and a halted Pi keeps
drawing PoE, so cycling its switch port boots it. The NUC gets a magic packet.

Run every 15 s by nut-wake.timer, as a small state machine kept in
/var/lib/nut-wake/state.json:

  idle        UPS on mains. Notes which hosts are up (link up on their switch
              port, as UniFi reports it; ping if UniFi can't be read).
  on-battery  The UPS went OB. The hosts seen up just before are the ones to
              bring back; a host already off stays off.
  restored    The UPS is back on mains. After --settle seconds, each of those
              hosts that is neither linked up nor answering ping is woken:
              its PoE port power-cycled, or a magic packet for wake=wol. Up to
              --attempts times, --retry seconds apart, then it gives up and
              says so in the metrics.

The UPS status comes from the UPS Tower directly, not from isa's dummy-ups
proxy, which keeps serving its last values when it loses the UPS Tower.

UniFi is reached through unifi-cli (SpechtLabs/unifi-cli, configured in
/etc/nut-wake/unifi.yaml). The switch ports come from its wired clients (MAC,
switch, port), so recabling needs no change here; a host that's off keeps the
port it was last seen on, in the state file. The power-cycle is unifi-cli's
`ports poe <switch> <port> cycle`, the Integration API's POWER_CYCLE action.

  nut-wake --config /etc/nut-wake/hosts.json             one run of the timer
  nut-wake --config ... --status                         what it sees now
  nut-wake --config ... --wake blade-pi1                 wake one host now
"""

import argparse
import concurrent.futures
import json
import os
import socket
import subprocess
import sys
import time

STATE_VERSION = 1


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ── UniFi ──

class UnifiError(Exception):
    pass


class Unifi:
    """UniFi through unifi-cli (SpechtLabs/unifi-cli): the console on the LAN,
    as /etc/nut-wake/unifi.yaml configures it (address, and the one
    certificate it trusts), with the API key in the environment."""

    def __init__(self, binary, config, key, home, timeout=20.0):
        self.binary = binary
        self.timeout = timeout
        # Its own config, the key, and a writable home for anything it keeps:
        # the unit's file system is read-only but for the state directory.
        self.env = {
            "PATH": "/usr/bin:/bin",
            "HOME": home,
            "XDG_CONFIG_HOME": home,
            "XDG_CACHE_HOME": home,
            "XDG_STATE_HOME": home,
            "UNIFI_CONFIG": config,
            "UNIFI_CREDENTIAL_STORE": "file",
            "UNIFI_API_KEY": key,
        }

    def run(self, *args, json_out=True):
        argv = [self.binary] + list(args) + (["--output", "json"] if json_out else [])
        try:
            r = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError) as e:
            raise UnifiError("unifi %s: %s: %s" % (" ".join(args), type(e).__name__, e))
        if r.returncode != 0:
            msg = " ".join(line.strip() for line in (r.stderr or r.stdout).strip().splitlines()[-4:])
            raise UnifiError("unifi %s: exit %d: %s" % (" ".join(args), r.returncode, msg[:400]))
        if not json_out:
            return None
        try:
            return json.loads(r.stdout)
        except ValueError:
            raise UnifiError("unifi %s: not JSON: %s" % (" ".join(args), r.stdout[:200]))

    def ports_by_mac(self):
        """{client mac: port} for the wired clients UniFi has online now, with
        their switch port's link and PoE. A host that's off isn't listed:
        nut-wake keeps the port it last saw it on in its state."""
        clients = [c for c in self.run("clients", "get", "--wired") or []
                   if c.get("mac") and c.get("uplinkDeviceName") and c.get("uplinkPortIdx")]
        ports = {}
        for sw in sorted({c["uplinkDeviceName"] for c in clients}):
            for p in self.run("ports", "get", sw) or []:
                ports[(sw, p.get("idx"))] = p
        out = {}
        for c in clients:
            sw, idx = c["uplinkDeviceName"], c["uplinkPortIdx"]
            p = ports.get((sw, idx), {})
            out[c["mac"].lower()] = {
                "switch_mac": (c.get("uplinkDeviceMac") or "").lower(),
                "switch_name": sw,
                "port_idx": idx,
                "up": bool(p.get("up")),
                "connected": bool(c.get("online", True)),
                "ip": c.get("ip") or "",
                "last_seen": 0,
                "port_poe": bool(p.get("poeCapable")),
                "poe_enable": (p.get("poeMode") or "off") != "off",
            }
        return out

    def power_cycle(self, switch_name, port_idx):
        self.run("ports", "poe", switch_name, str(int(port_idx)), "cycle", "--yes", json_out=False)


# ── Hosts ──

def ping(ip, count=3, timeout=1):
    if not ip:
        return False
    for _ in range(count):
        if subprocess.run(["ping", "-n", "-q", "-c", "1", "-W", str(timeout), ip],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return True
    return False


def ping_all(ips):
    """{ip: answered} for the IPs, in parallel."""
    ips = sorted({ip for ip in ips if ip})
    if not ips:
        return {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        return dict(zip(ips, ex.map(ping, ips)))


def magic_packet(mac, broadcast):
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise ValueError("bad MAC %r" % mac)
    payload = b"\xff" * 6 + raw * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for port in (9, 7):
            s.sendto(payload, (broadcast, port))
    finally:
        s.close()


def ups_status(ups, upstream, timeout):
    try:
        res = subprocess.run(["upsc", "%s@%s" % (ups, upstream), "ups.status"],
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log("upsc %s@%s: timed out" % (ups, upstream))
        return None
    flags = set(res.stdout.split()) if res.returncode == 0 else set()
    if not flags & {"OL", "OB"}:
        log("upsc %s@%s: exit %d: %s" % (ups, upstream, res.returncode, (res.stderr or res.stdout).strip()))
        return None
    return flags


# ── State ──

def load_state(path):
    try:
        with open(path) as f:
            s = json.load(f)
        if s.get("version") == STATE_VERSION:
            return s
    except (OSError, ValueError):
        pass
    return {"version": STATE_VERSION, "phase": "idle", "hosts": {}, "event": None, "totals": {}}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def observe(cfg, unifi, state, now):
    """Look at every host: {name: True/False/None (unknown)}. Updates the
    hosts' last-known IP, port and last time up in the state."""
    ports, unifi_ok = {}, False
    if unifi is not None:
        try:
            ports = unifi.ports_by_mac()
            unifi_ok = True
        except UnifiError as e:
            log("unifi: %s" % e)
    seen = {}
    for h in cfg["hosts"]:
        name, mac = h["name"], h["mac"].lower()
        hs = state["hosts"].setdefault(name, {})
        p = ports.get(mac)
        if p:
            hs["port"] = {k: p[k] for k in ("switch_mac", "switch_name", "port_idx", "port_poe", "poe_enable")}
            if p["ip"]:
                hs["ip"] = p["ip"]
            seen[name] = p["up"] and p["connected"]
        else:
            seen[name] = None
    # A host UniFi doesn't show as up is asked itself, at its last IP: a wrong
    # "down" is what would cut a running host's power. (Without UniFi, every
    # host is asked; a PoE host can't be woken then anyway.) A host with no
    # known IP that UniFi has never seen stays unknown (None).
    ask = [n for n, up in seen.items() if up is not True and state["hosts"][n].get("ip")]
    answers = ping_all(state["hosts"][n]["ip"] for n in ask)
    for n in ask:
        seen[n] = bool(answers.get(state["hosts"][n]["ip"]))
    for n, up in seen.items():
        if up:
            state["hosts"][n]["last_up"] = now
    return seen, unifi_ok


def wake(cfg, unifi, state, name, dry_run=False):
    """Wake one host; returns (method, error or None)."""
    h = next(x for x in cfg["hosts"] if x["name"] == name)
    hs = state["hosts"].get(name, {})
    if h.get("wake") == "wol":
        if dry_run:
            return "wol", None
        try:
            magic_packet(h["mac"], cfg["wol_broadcast"])
            return "wol", None
        except (OSError, ValueError) as e:
            return "wol", "%s: %s" % (type(e).__name__, e)
    port = hs.get("port")
    if unifi is None:
        return "poe", "no UniFi API key"
    if not port:
        return "poe", "UniFi knows no switch port for %s" % h["mac"]
    if not port.get("port_poe") or not port.get("poe_enable"):
        return "poe", "port %s on %s delivers no PoE" % (port["port_idx"], port["switch_name"])
    if dry_run:
        return "poe", None
    try:
        unifi.power_cycle(port["switch_name"], int(port["port_idx"]))
        return "poe", None
    except (UnifiError, KeyError, ValueError) as e:
        return "poe", str(e)


def step(cfg, unifi, state, flags, now, dry_run=False):
    """One run of the state machine."""
    seen, unifi_ok = observe(cfg, unifi, state, now)
    phase = state["phase"]
    ev = state.get("event")
    on_battery = flags is not None and "OB" in flags
    on_mains = flags is not None and "OL" in flags and "OB" not in flags

    if phase == "idle" and on_battery:
        # Up within the window before the outage: the hosts to bring back.
        window = cfg["seen_window"]
        cand = sorted(n for n, hs in state["hosts"].items()
                      if "last_up" in hs and now - hs["last_up"] <= window and any(h["name"] == n for h in cfg["hosts"]))
        state["event"] = ev = {"ob_at": now, "ol_at": None, "hosts": cand,
                               "attempts": {}, "last_attempt": {}, "errors": {}}
        state["phase"] = phase = "on-battery"
        log("on battery: will bring back %s once the mains return" % (", ".join(cand) or "nothing"))
    elif phase == "on-battery":
        if on_mains:
            ev["ol_at"] = now
            state["phase"] = phase = "restored"
            log("mains back after %ds; waking hosts in %ds" % (now - ev["ob_at"], cfg["settle"]))
        elif now - ev["ob_at"] > cfg["max_event"]:
            log("on battery for over %ds by the state file: dropping the event" % cfg["max_event"])
            state["phase"], state["event"] = "idle", None
    elif phase == "restored":
        if on_battery:
            state["phase"] = phase = "on-battery"
            log("on battery again; waiting for the mains")
        elif on_mains and now - ev["ol_at"] >= cfg["settle"]:
            down = [n for n in ev["hosts"] if seen.get(n) is False]
            unknown = [n for n in ev["hosts"] if seen.get(n) is None]
            for n in down:
                tries = ev["attempts"].get(n, 0)
                if tries >= cfg["attempts"] or now - ev["last_attempt"].get(n, 0) < cfg["retry"]:
                    continue
                method, err = wake(cfg, unifi, state, n, dry_run)
                ev["attempts"][n] = tries + 1
                ev["last_attempt"][n] = now
                key = "%s/%s" % (n, method)
                state["totals"][key] = state["totals"].get(key, 0) + (0 if dry_run else 1)
                if err:
                    ev["errors"][n] = err
                    state["totals"]["failed/" + n] = state["totals"].get("failed/" + n, 0) + 1
                    log("wake %s (%s) failed: %s" % (n, method, err))
                else:
                    ev["errors"].pop(n, None)
                    log("woke %s (%s)%s, try %d" % (n, method, " [dry run]" if dry_run else "", tries + 1))
            exhausted = all(ev["attempts"].get(n, 0) >= cfg["attempts"]
                            and now - ev["last_attempt"].get(n, 0) >= cfg["retry"] for n in down)
            if not down and not unknown:
                log("all %d hosts back" % len(ev["hosts"]))
                finish(state, now, [])
            elif (down and exhausted and not unknown) or now - ev["ol_at"] > cfg["max_restore"]:
                left = sorted(down + unknown)
                log("giving up on %s" % ", ".join(left))
                finish(state, now, left)
    return seen, unifi_ok


def finish(state, now, gave_up):
    state["last_event"] = dict(state["event"], done_at=now, gave_up=gave_up)
    state["phase"], state["event"] = "idle", None


# ── Metrics ──

PHASES = {"idle": 0, "on-battery": 1, "restored": 2}


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def write_metrics(path, cfg, state, seen, ups_ok, unifi_ok, now):
    lines = []

    def metric(name, help_, samples):
        lines.append("# HELP %s %s" % (name, help_))
        lines.append("# TYPE %s %s" % (name, "counter" if name.endswith("_total") else "gauge"))
        for labels, value in samples:
            lbl = ",".join('%s="%s"' % (k, esc(v)) for k, v in labels.items())
            lines.append("%s%s %s" % (name, "{%s}" % lbl if lbl else "", repr(float(value))))

    ev = state.get("event") or {}
    last = state.get("last_event") or {}
    gave_up = set(last.get("gave_up") or [])
    metric("nut_wake_ups_read_ok", "1 if the last run read ups.status from the UPS Tower.", [({}, 1 if ups_ok else 0)])
    metric("nut_wake_unifi_up", "1 if the last run read the switch ports from UniFi. 0: PoE hosts can't be woken.",
           [({}, 1 if unifi_ok else 0)])
    metric("nut_wake_phase", "0 idle (on mains), 1 on battery, 2 mains back: waking the hosts that shut down.",
           [({}, PHASES[state["phase"]])])
    metric("nut_wake_host_up", "1 if the host's switch port is linked up or it answers ping; 0 down. Absent: unknown.",
           [({"host": n}, 1 if up else 0) for n, up in sorted(seen.items()) if up is not None])
    metric("nut_wake_host_pending", "1 for a host that was up when the UPS went on battery and is to be woken.",
           [({"host": n}, 1) for n in ev.get("hosts", [])])
    # Cleared once the host is back, so an alert on it resolves by itself.
    metric("nut_wake_host_gave_up", "1 if the last outage ended with this host still down after every wake attempt.",
           [({"host": n}, 1) for n in sorted(gave_up) if not seen.get(n)])
    totals = state.get("totals", {})
    metric("nut_wake_attempts_total", "Wake attempts: PoE port power-cycles and magic packets.",
           [({"host": k.split("/")[0], "method": k.split("/")[1]}, v) for k, v in sorted(totals.items())
            if not k.startswith("failed/")])
    metric("nut_wake_failures_total", "Wake attempts that failed to send (UniFi refused, no port, no PoE).",
           [({"host": k.split("/", 1)[1]}, v) for k, v in sorted(totals.items()) if k.startswith("failed/")])
    if last.get("done_at"):
        metric("nut_wake_last_event_timestamp_seconds", "When the last outage's wake-up finished.",
               [({}, last["done_at"])])
    metric("nut_wake_timestamp_seconds", "When this file was written.", [({}, now)])
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# ── Main ──

def read_key(path):
    if not path:
        return None
    try:
        with open(path) as f:
            key = f.read().strip()
        return key or None
    except OSError as e:
        log("api key %s: %s" % (path, e))
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="hosts.json: hosts, unifi-cli and its config, timings")
    ap.add_argument("--state", default="/var/lib/nut-wake/state.json")
    ap.add_argument("--dir", help="node_exporter textfile directory for nut-wake.prom")
    ap.add_argument("--api-key-file", help="default: $CREDENTIALS_DIRECTORY/unifi-api-key, else /etc/nut-wake/unifi-api-key")
    ap.add_argument("--dry-run", action="store_true", help="decide, but neither cycle a port nor send a packet")
    ap.add_argument("--status", action="store_true", help="print what it sees and the state, change nothing")
    ap.add_argument("--wake", metavar="HOST", help="wake this host now, if it's down")
    ap.add_argument("--force", action="store_true", help="with --wake: even if it looks up")
    a = ap.parse_args()

    with open(a.config) as f:
        cfg = json.load(f)
    # The unit passes the key as a credential; by hand (sudo) it's read where
    # Buckle puts it.
    key_file = a.api_key_file or (os.path.join(os.environ["CREDENTIALS_DIRECTORY"], "unifi-api-key")
                                  if os.environ.get("CREDENTIALS_DIRECTORY") else "/etc/nut-wake/unifi-api-key")
    key = read_key(key_file)
    unifi = Unifi(cfg["unifi_cli"], cfg["unifi_config"], key, os.path.dirname(os.path.abspath(a.state))) if key else None
    state = load_state(a.state)
    now = time.time()

    if a.status or a.wake:
        seen, unifi_ok = observe(cfg, unifi, state, now)
        if a.wake:
            if a.wake not in seen:
                sys.exit("unknown host %s (hosts: %s)" % (a.wake, ", ".join(sorted(seen))))
            if seen[a.wake] and not a.force:
                sys.exit("%s is up (link up or answers ping); --force to cut its power anyway" % a.wake)
            method, err = wake(cfg, unifi, state, a.wake, a.dry_run)
            if err:
                sys.exit("wake %s (%s): %s" % (a.wake, method, err))
            print("woke %s (%s)%s" % (a.wake, method, " [dry run]" if a.dry_run else ""))
            return
        print(json.dumps({"unifi_up": unifi_ok, "hosts": seen, "state": state}, indent=1, sort_keys=True))
        return

    flags = ups_status(cfg["ups"], cfg["upstream"], 10)
    seen, unifi_ok = step(cfg, unifi, state, flags, now, a.dry_run)
    save_state(a.state, state)
    if a.dir:
        write_metrics(os.path.join(a.dir, "nut-wake.prom"), cfg, state, seen, flags is not None, unifi_ok, now)


if __name__ == "__main__":
    main()
