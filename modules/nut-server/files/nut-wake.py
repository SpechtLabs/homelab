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

The switch ports come from UniFi (stat/device: each port's last connected
MAC), so recabling needs no change here. UniFi's legacy command endpoint
doesn't power-cycle on this controller (api.err.NotFound); the Integration
API's port action does.

  nut-wake --config /etc/nut-wake/hosts.json             one run of the timer
  nut-wake --config ... --status                         what it sees now
  nut-wake --config ... --wake blade-pi1                 wake one host now
"""

import argparse
import concurrent.futures
import hashlib
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse

STATE_VERSION = 1


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ── UniFi ──

class UnifiError(Exception):
    pass


class Unifi:
    """The UniFi OS controller's Network API, with the API key and a pinned
    certificate (UniFi OS serves a self-signed one)."""

    def __init__(self, url, key, cert_sha256, timeout=10.0):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or not u.hostname:
            raise UnifiError("unifi url must be https://host: %r" % url)
        self.host, self.port = u.hostname, u.port or 443
        self.key = key
        self.pin = cert_sha256.replace(":", "").lower()
        self.timeout = timeout
        self._site = None
        self._device_ids = {}

    def request(self, method, path, body=None):
        ctx = ssl.create_default_context()
        # Pinned below instead: the certificate is self-signed (CN=unifi.local).
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=ctx)
        try:
            conn.connect()
            der = conn.sock.getpeercert(binary_form=True)
            got = hashlib.sha256(der).hexdigest()
            if self.pin and got != self.pin:
                raise UnifiError("certificate sha256 %s, expected %s: not the controller, or its "
                                 "certificate changed (nut_wake_unifi_cert_sha256)" % (got, self.pin))
            headers = {"X-API-KEY": self.key, "Accept": "application/json"}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as e:
            raise UnifiError("%s %s: %s: %s" % (method, path, type(e).__name__, e))
        finally:
            conn.close()
        if resp.status // 100 != 2:
            raise UnifiError("%s %s: HTTP %d: %s" % (method, path, resp.status, text[:300]))
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            raise UnifiError("%s %s: not JSON: %s" % (method, path, text[:200]))

    def ports_by_mac(self):
        """{client mac: port} over every switch, from each port's last
        connection. A MAC seen on several ports keeps the connected one, else
        the most recently seen."""
        data = self.request("GET", "/proxy/network/api/s/default/stat/device").get("data", [])
        out = {}
        for dev in data:
            for p in dev.get("port_table") or []:
                lc = p.get("last_connection") or {}
                mac = (lc.get("mac") or "").lower()
                if not mac:
                    continue
                port = {
                    "switch_mac": (dev.get("mac") or "").lower(),
                    "switch_name": dev.get("name") or dev.get("model") or "",
                    "port_idx": p.get("port_idx"),
                    "up": bool(p.get("up")),
                    "connected": bool(lc.get("connected")),
                    "ip": lc.get("ip") or "",
                    "last_seen": lc.get("last_seen") or 0,
                    "port_poe": bool(p.get("port_poe")),
                    "poe_enable": bool(p.get("poe_enable")),
                }
                old = out.get(mac)
                if old is None or (port["connected"], port["last_seen"]) > (old["connected"], old["last_seen"]):
                    out[mac] = port
        return out

    def site_id(self):
        if self._site is None:
            sites = self.request("GET", "/proxy/network/integration/v1/sites").get("data", [])
            match = [s for s in sites if s.get("internalReference") == "default"] or sites
            if not match:
                raise UnifiError("no site")
            self._site = match[0]["id"]
        return self._site

    def device_id(self, mac):
        if mac not in self._device_ids:
            site = self.site_id()
            offset = 0
            while True:
                page = self.request("GET", "/proxy/network/integration/v1/sites/%s/devices?limit=200&offset=%d"
                                    % (site, offset))
                for d in page.get("data", []):
                    self._device_ids[(d.get("macAddress") or "").lower()] = d["id"]
                offset += page.get("count", 0)
                if not page.get("count") or offset >= page.get("totalCount", 0):
                    break
        if mac not in self._device_ids:
            raise UnifiError("no UniFi device with MAC %s" % mac)
        return self._device_ids[mac]

    def power_cycle(self, switch_mac, port_idx):
        path = "/proxy/network/integration/v1/sites/%s/devices/%s/interfaces/ports/%d/actions" % (
            self.site_id(), self.device_id(switch_mac), port_idx)
        self.request("POST", path, {"action": "POWER_CYCLE"})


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
        unifi.power_cycle(port["switch_mac"], int(port["port_idx"]))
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
    ap.add_argument("--config", required=True, help="hosts.json: hosts, UniFi URL and pin, timings")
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
    unifi = Unifi(cfg["unifi_url"], key, cfg["unifi_cert_sha256"]) if key else None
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
