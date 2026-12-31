# UPS and NUT

Sources: [modules/nut-server](https://github.com/SpechtLabs/homelab/tree/main/modules/nut-server),
[modules/nut-client](https://github.com/SpechtLabs/homelab/tree/main/modules/nut-client),
[vars/defaults.yaml](https://github.com/SpechtLabs/homelab/blob/main/vars/defaults.yaml) and the
groups in [buckle.yaml](https://github.com/SpechtLabs/homelab/blob/main/buckle.yaml). UPS values
from `upsc ups@localhost` on isa, 2026-11-26.

## The UPS

| | |
|---|---|
| Model | Ubiquiti `TOWER_1000VA_230V`, line-interactive, 1000 VA / 600 W nominal |
| Address | 192.168.0.154 (`UPSTower.local`), NUT on 3493 with SSL, UPS name `ups`. Static since 2026-12-31, set on the device: UniFi Devices > UPS Tower > Settings > IP Settings |
| Logins | accepts any; reading it needs none, and isa's proxy only reads |
| Instant commands | `load.off`, `load.on`, `shutdown.reboot`, `test.battery.start` (`upscmd -l ups@192.168.0.154`); no `ups.delay.shutdown`, no `battery.charge.low` or `battery.runtime.low` |
| Runtime | `battery.runtime` 1157 s (about 19 min) at `ups.load` 22 % with everything on it |
| Self-test | weekly (`ups.test.interval` 604800); last 2026-11-25, `done and passed` |

## The chain

```mermaid
flowchart LR
  ups["UPS Tower<br/>192.168.0.154:3493 (ups)"]
  subgraph isa
    drv["nut-driver@ups<br/>dummy-ups, repeater, 2 s poll"]
    upsd["upsd :3493 (0.0.0.0)"]
    mon["upsmon, primary<br/>ups@localhost as admin"]
    met["ups-metrics<br/>every 30 s"]
  end
  svc(["svc:nut<br/>nut.sphinx-map.ts.net:3493"])
  pis["upsmon, secondary<br/>14 Pis + nuc"]
  hass["Home Assistant<br/>192.168.0.118:3493, LAN, reads only"]
  nas["NAS: DSM upsmon, secondary<br/>192.168.0.118:3493, LAN"]
  ups --> drv --> upsd --> svc --> pis
  upsd --> mon
  upsd --> met
  upsd --> hass
  upsd --> nas
```

upsd sees every `svc:nut` client as `127.0.0.1`, and isa's own upsmon too; it authenticates by
user and password, so that's fine. The NAS comes over the LAN and shows up as `192.168.0.64`.
`upsc -c ups@localhost` on isa lists one line per logged-in upsmon: 17 with every Pi, the NUC,
the NAS and isa's primary up. Home Assistant only reads
variables and doesn't log in, so it isn't counted and doesn't take part in the shutdown.

The FSD flag lives in isa's upsd, not in the UPS: `upsc ups@localhost ups.status` shows it,
`upsc ups@192.168.0.154` doesn't. The NAS reads isa's upsd, so it sees the flag.

## Who shuts down when

| Hosts | Buckle setting | On battery (`ONBATT`) | `FSD` seen | `FINALDELAY` |
|---|---|---|---|---|
| clusterpi-leader, clusterpi-worker1..4, storagepi-ceph1..3, blade-pi1..4, nuc | `nut-client`, `nut_shutdown_affinity: early` | upssched starts timer `onbatt_shutdown`, 60 s (`nut_onbatt_grace`); then `systemctl poweroff -i`. `ONLINE` cancels it | `immediate_shutdown`: `systemctl poweroff -i` | 5 s |
| jumphost, timepi | `nut-client` + `nut-late` (affinity `late`) | nothing | `delayed_shutdown`: `systemctl poweroff -i` right away | 180 s |
| isa | `nut-server`: primary | nothing | it sets FSD itself, on `OB LB`; then waits up to `HOSTSYNC` (30 s, `nut_hostsync`) for the secondaries to log out, then `FINALDELAY`, then `SHUTDOWNCMD` | 5 s (`nut_finaldelay`) |
| NAS | DSM, not Buckle ([settings](nas.md#the-ups-client)) | DSM starts timer `waittimeup`, 300 s; then safe mode: services stopped, volumes unmounted | safe mode, unless `ups.status` still says `OL` | 5 s |
| Home Assistant | not managed | reads UPS status only; nothing shuts it down | | |

`SHUTDOWNCMD` is `/sbin/shutdown -h +0` everywhere. A secondary that sees `OB LB` without FSD
(isa's primary gone) waits `HOSTSYNC` (15 s), then shuts down on its own after its
`FINALDELAY`. There's no FSD on a timer and no kill-power; why is in
[How power-loss shutdown is ordered](../explanation/power-loss-shutdown.md).

## Waking the early hosts

If the mains come back before the battery is flat, the outlets never lose power and the early
hosts stay off. `nut-wake` on isa (every 15 s, `nut-wake.timer`) brings back the ones that were
up when the UPS went on battery:

| Phase | What `nut-wake` does |
|---|---|
| on mains | notes every host in `nut_wake_hosts` that is up: UniFi has it online as a wired client on a linked-up switch port (`unifi clients get` and `unifi ports get`, by MAC), or, if UniFi doesn't say so, answering ping at its last IP |
| `OB` seen (from the UPS Tower directly) | the hosts up in the last `nut_wake_seen_window` (120 s) are the ones to bring back; a host already off stays off |
| `OL` again for `nut_wake_settle` (120 s) | each of those hosts that is neither linked up nor answering ping is woken: its Lab-TOR PoE port power-cycled with `unifi ports poe <switch> <port> cycle` (the Integration API's `POWER_CYCLE`), or a magic packet to 192.168.0.255 for the NUC (`wake: wol`). `nut_wake_attempts` (2) tries, `nut_wake_retry` (300 s) apart, then it gives up |
| `OB` again before that | back to waiting for the mains |

| Host | Wakes by |
|---|---|
| blade-pi1..4 | PoE, Lab-TOR ports 1–4 |
| storagepi-ceph1..3 | PoE, ports 6–8 |
| clusterpi-leader, clusterpi-worker1..4 | PoE, ports 9–13 (worker3's PoE HAT is dead) |
| nuc | Wake-on-LAN (port 18 has no PoE); module `wake-on-lan` arms the NIC, the BIOS must allow it |

The ports are what UniFi reported on 2026-11-28; `nut-wake` looks them up each run, so recabling
needs no change. UniFi lists only the clients that are online, so a host that's off keeps the port
`nut-wake` last saw it on, in its state file. A halted Pi keeps drawing PoE (about 3 W on a blade), which is why the port can
be cycled. jumphost, timepi and isa aren't in the list: they only go down on FSD, with isa, and
nothing is left to wake them.

Tested on blade-pi1, halted by hand, then woken from isa with `nut-wake --wake blade-pi1`:

| Date | Through | Halted blade on port 1 | Back |
|---|---|---|---|
| 2026-11-28 | `nut-wake`'s own HTTPS client | about 3.1 W, link down | 40 s after the cycle |
| 2026-11-30 | unifi-cli 0.1.0 | 3.17 W, link down, no ping (`nut-wake` saw it down 80 s after `poweroff`) | ping after 30 s, SSH after 37 s, Kubernetes node Ready about 60 s after the cycle |

The second run drained the node first and uncordoned it afterwards, the same steps as
[Power a blade off and on](https://backstage.k8s.specht-labs.de/docs/default/system/compute-blades/how-to/power-a-blade-off-and-on/).

By hand, on isa:

```sh
sudo nut-wake --config /etc/nut-wake/hosts.json --status          # what it sees, and its state
sudo nut-wake --config /etc/nut-wake/hosts.json --wake blade-pi1   # wake one host now (refuses if it's up)
```

`nut-wake` reaches UniFi through [unifi-cli](https://github.com/SpechtLabs/unifi-cli)
(`/usr/local/bin/unifi`, version `unifi_cli_version` in vars/versions.yaml, since 2026-11-30),
on the LAN, not through the cloud. The console is the UCG Ultra at 192.168.0.1. Its self-signed
certificate is for `unifi.local` only (valid until 2029-02-26), so isa's `/etc/hosts` maps
`unifi.local` to `nut_wake_unifi_ip`, and `/etc/nut-wake/unifi.yaml` trusts exactly that
certificate (`caFile`, [unifi-console.pem](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/unifi-console.pem)).
The API key reaches unifi-cli as `UNIFI_API_KEY`, from the unit's credential.

By hand, on isa (in `bash`), the same way `nut-wake` calls it:

```sh
sudo env UNIFI_CONFIG=/etc/nut-wake/unifi.yaml UNIFI_CREDENTIAL_STORE=file \
  UNIFI_API_KEY="$(sudo cat /etc/nut-wake/unifi-api-key)" unifi ports get Lab-TOR
```

The console refuses to power-cycle a port that supplies no power (HTTP 422, "Port is not
supplying power"): a host whose PoE HAT draws nothing can't be woken this way.

`mise run test-nut-wake` simulates its decisions through power cuts (short and long outages,
mains flapping, a host that answers ping, no UniFi, no UPS status) with fakes, touching
nothing; CI runs it on every push ([test_nut_wake.py](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/tests/test_nut_wake.py)).

## upsmon settings

| Setting | Clients (`nut-client`) | isa (`nut-server`) |
|---|---|---|
| `MONITOR` | `ups@nut.sphinx-map.ts.net 1 monuser <NUT_MONITOR_PASSWORD> secondary` | `ups@localhost 1 admin <NUT_ADMIN_PASSWORD> primary` |
| `POLLFREQ` / `POLLFREQALERT` | 5 / 5 | 5 / 5 |
| `HOSTSYNC` | 15 | 30 (`nut_hostsync`) |
| `DEADTIME` | 30 | 15 |
| `NOCOMMWARNTIME` | 300 | 300 |
| `RBWARNTIME` | 43200 | 43200 |
| `FINALDELAY` | 5 (early), 180 (late) | 5 (`nut_finaldelay`) |
| `POWERDOWNFLAG` | `/etc/nut/killpower` (a secondary never writes it) | none, on purpose |
| `NOTIFYCMD` | `/sbin/upssched` | none |
| `NOTIFYFLAG` | `ONLINE`, `ONBATT`, `FSD`: `SYSLOG+EXEC` | defaults |
| `RUN_AS_USER` | root | default |

## Files

| Host | File | Template |
|---|---|---|
| isa | `/etc/nut/nut.conf` (`MODE=netserver`) | [nut-server/files/nut.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/nut.conf.j2) |
| isa | `/etc/nut/ups.conf` (`dummy-ups`, `port = ups@192.168.0.154`) | [ups.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/ups.conf.j2) |
| isa | `/etc/nut/upsd.conf` | [upsd.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/upsd.conf.j2) |
| isa | `/etc/nut/upsd.users` | [upsd.users.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/upsd.users.j2) |
| isa | `/etc/nut/upsmon.conf` | [nut-server/files/upsmon.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/upsmon.conf.j2) |
| isa | `/usr/local/sbin/ups-metrics`, `ups-metrics.service`, `ups-metrics.timer` | [ups-metrics.py](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/ups-metrics.py) |
| isa | `/var/lib/prometheus/node-exporter/ups.prom` | written by `ups-metrics` |
| isa | `/usr/local/sbin/nut-wake`, `nut-wake.service`, `nut-wake.timer` | [nut-wake.py](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/nut-wake.py) |
| isa | `/etc/nut-wake/hosts.json` (hosts, unifi-cli and its config, timings) | [nut-wake.json.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/nut-wake.json.j2) |
| isa | `/etc/nut-wake/unifi.yaml` (unifi-cli: the console, its certificate) and `unifi-console.pem` | [nut-wake-unifi.yaml.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/files/nut-wake-unifi.yaml.j2) |
| isa | `/usr/local/bin/unifi` (unifi-cli, from its GitHub release) and the `unifi.local` line in `/etc/hosts` | nut-server module.yaml |
| isa | `/etc/nut-wake/unifi-api-key` (root, 0600; the unit reads it as a credential) | secret `UNIFI_API_KEY` |
| isa | `/var/lib/nut-wake/state.json` | written by `nut-wake`: phase, outage, attempts |
| isa | `/var/lib/prometheus/node-exporter/nut-wake.prom` | written by `nut-wake` |
| isa, nuc | `/etc/systemd/system/wake-on-lan.service` (`ethtool -s <iface> wol g` at boot) | [wake-on-lan.service.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/wake-on-lan/files/wake-on-lan.service.j2) |
| clients | `/etc/nut/nut.conf` (`MODE=netclient`) | [nut-client/files/nut.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-client/files/nut.conf.j2) |
| clients | `/etc/nut/upsmon.conf` | [nut-client/files/upsmon.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-client/files/upsmon.conf.j2) |
| clients | `/etc/nut/upssched.conf` | [upssched.conf.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-client/files/upssched.conf.j2) |
| clients | `/etc/nut/upssched-cmd` | [upssched-cmd.j2](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-client/files/upssched-cmd.j2) |
| clients | `/usr/local/sbin/nut-client-metrics`, `nut-client-metrics.service`, `nut-client-metrics.timer` | [nut-client-metrics.py](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-client/files/nut-client-metrics.py) |
| clients | `/var/lib/prometheus/node-exporter/nut-client.prom` | written by `nut-client-metrics` |

The NUT files are `root:nut`, mode 0640 (`upssched-cmd` 0750): read them with `sudo`.

Units: `nut-server`, `nut-monitor`, `nut-driver@ups`, `ups-metrics.timer` and `nut-wake.timer` on isa;
`nut-monitor` and `nut-client-metrics.timer` on the clients.

## Users and secrets

| upsd user | Rights | Who logs in | Password (on the Buckle server, `/etc/buckle/secrets/`) |
|---|---|---|---|
| `admin` (`nut_admin_user`) | `actions = set, fsd`, `instcmds = all`, `upsmon primary` | isa's upsmon | `NUT_ADMIN_PASSWORD` |
| `monuser` (`nut_monitor_user`) | `upsmon secondary` | the Pis, the NUC and the NAS (DSM) | `NUT_MONITOR_PASSWORD` |

`UNIFI_API_KEY` (same directory) is a UniFi Network API key for `nut-wake`. It acts as the UniFi
user who created it; today that's the key from the admin's own `unifi-cli` config.

Rotating the NUT passwords changes both ends; they're in the same revision, so one rollout does
it ([bootstrap/README.md](https://github.com/SpechtLabs/homelab/blob/main/bootstrap/README.md)).
The NAS isn't in that rollout, and DSM's Control Panel has no field for the login: DSM writes the
user and password into `/etc/ups/upsmon.conf` itself. A new `NUT_MONITOR_PASSWORD` would lock the
NAS out, so give it a upsd user of its own before rotating that one.

## Vars

| Var | Value | Defined in |
|---|---|---|
| `nut_server_host` | `nut.{{ vars.tailnet }}` | vars/defaults.yaml |
| `nut_ups_name` | `ups` | vars/defaults.yaml |
| `nut_upstream_host` | `192.168.0.154` | nut-server module.yaml |
| `nut_admin_user` / `nut_monitor_user` | `admin` / `monuser` | nut-server (`nut_monitor_user` also in nut-client) |
| `nut_listen` | `0.0.0.0` | nut-server |
| `nut_hostsync` | `30` | nut-server |
| `nut_finaldelay` | `5` | nut-server |
| `nut_shutdown_affinity` | `early`; `late` for group `nut-late` | nut-client; buckle.yaml |
| `nut_onbatt_grace` | `60` | nut-client |
| `nut_wake_hosts` | the 13 early hosts: name, LAN MAC, `wake: poe` or `wol` | nut-server |
| `nut_wake_unifi_address`, `nut_wake_unifi_ip` | `https://unifi.local`, `192.168.0.1` (the `/etc/hosts` line) | nut-server |
| `unifi_cli_version` | `0.2.2` (Renovate) | vars/versions.yaml |
| `nut_wake_wol_broadcast` | `192.168.0.255` | nut-server |
| `nut_wake_seen_window` / `nut_wake_settle` / `nut_wake_retry` / `nut_wake_attempts` | `120` / `120` / `300` / `2` | nut-server |
| `nut_wake_max_restore` / `nut_wake_max_event` | `1800` (give up on hosts nobody can see) / `43200` (forget an older outage in the state file) | nut-server |

## Health checks

| Module | Check | What it runs | Required |
|---|---|---|---|
| nut-server | `upsd` | TCP connect to `127.0.0.1:3493` | yes |
| nut-server | `proxied-ups` | `upsc ups@localhost ups.status` exits 0 | yes |
| nut-server | `upstream-ups` | `upsc ups@192.168.0.154 ups.status` exits 0: `dummy-ups` keeps serving its last values when it loses the UPS Tower, so `proxied-ups` alone passes | yes |
| nut-server | `primary` | `nut-monitor` active, and this boot's last upsd log line for `admin@` is `logged into UPS [ups]` | yes |
| nut-server | `svc-nut` | `upsc ups@nut.sphinx-map.ts.net ups.status` exits 0 | no (a fresh host can beat the policy that approves it) |
| nut-server | `metrics` | `ups.prom` younger than 3 min with `ups_metrics_up{ups="ups"} 1` | no |
| nut-server | `wake` | `nut-wake.prom` younger than 2 min with `nut_wake_unifi_up 1.0` | no |
| wake-on-lan | `armed` | `ethtool <iface>` shows `Wake-on: g` | no |
| nut-client | `monitor` | `nut-monitor` active for 30 s | yes |
| nut-client | `ups-reachable` | `upsc ups@nut.sphinx-map.ts.net ups.status` exits 0 | yes |

## Metrics

From `ups-metrics` on isa, every 30 s, all with `ups="ups"` (plus `job="integrations/unix"`,
`instance="isa:9100"`). The alerts are in [Monitoring](monitoring.md#alerts), the dashboard is
`UPS & NUT` (uid `ups-nut`, folder Infrastructure).

| Metric | From |
|---|---|
| `ups_status{flag}` | `ups.status`: 0 or 1 for `OL`, `OB`, `LB`, `FSD`, `RB`, `CHRG`, `DISCHRG`, `OFF`, `OVER`, `BYPASS`, and any other flag while it's set |
| `ups_battery_charge_percent`, `ups_battery_runtime_seconds`, `ups_battery_voltage_volts` | `battery.charge`, `battery.runtime`, `battery.voltage` |
| `ups_load_percent`, `ups_realpower_watts` | `ups.load`, `ups.realpower` |
| `ups_input_voltage_volts`, `ups_input_frequency_hertz`, `ups_output_voltage_volts` | `input.voltage`, `input.frequency`, `output.voltage` |
| `ups_temperature_celsius` | `ups.temperature` |
| `ups_test_failed`, `ups_test_last_timestamp_seconds` | `ups.test.result` (1 if it mentions fail, error or warn), `ups.test.date` |
| `ups_clients` | lines of `upsc -c ups@localhost` |
| `ups_upstream_up{upstream}` | `upsc ups@192.168.0.154 ups.status` from isa, straight to the UPS Tower: 0 means the proxy serves stale data |
| `ups_primary_monitor_up` | `systemctl is-active nut-monitor` on isa: the primary upsmon runs (logged in is the Buckle check `primary`) |
| `ups_metrics_up`, `ups_metrics_last_success_timestamp_seconds`, `ups_metrics_duration_seconds` | the read itself; a failed read keeps the last success's timestamp. It also reads `ups.status` from the UPS Tower directly: unreachable, or OL/OB differing from the proxy's, is a failed read |

From `nut-client-metrics` on every NUT client, every 30 s, all with `ups="ups"` (plus
`job="integrations/unix"`, `instance="<host>:9100"`). upsd sees every client as `127.0.0.1`
behind `svc:nut`, so these are what name a missing host.

| Metric | From |
|---|---|
| `nut_client_monitor_up` | `systemctl is-active nut-monitor` |
| `nut_client_ups_reachable`, `nut_client_ups_read_duration_seconds` | `upsc ups@nut.sphinx-map.ts.net ups.status` exits 0 with output; how long it took |
| `nut_client_info{affinity, server}` | `nut_shutdown_affinity` and `nut_server_host` |
| `nut_client_onbatt_grace_seconds` | `nut_onbatt_grace`, early hosts only |
| `nut_client_finaldelay_seconds` | upsmon's `FINALDELAY` |
| `nut_client_metrics_timestamp_seconds` | when the file was written |

From `nut-wake` on isa, every 15 s (`job="integrations/unix"`, `instance="isa:9100"`):

| Metric | From |
|---|---|
| `nut_wake_ups_read_ok` | `upsc ups@192.168.0.154 ups.status` answered |
| `nut_wake_unifi_up` | UniFi's `stat/device` answered with the pinned certificate; 0 means PoE hosts can't be woken |
| `nut_wake_phase` | 0 on mains, 1 on battery, 2 mains back and waking |
| `nut_wake_host_up{host}` | 1 linked up or answering ping, 0 neither; absent when unknown |
| `nut_wake_host_pending{host}` | to be woken in the current outage |
| `nut_wake_host_gave_up{host}` | the last outage ended with it still down; cleared once it's back |
| `nut_wake_attempts_total{host, method}`, `nut_wake_failures_total{host}` | PoE cycles and magic packets sent; sends that failed |
| `nut_wake_last_event_timestamp_seconds`, `nut_wake_timestamp_seconds` | when the last outage's wake-up finished; when the file was written |

## `ups.status` values you'll see

`OL` on line power, `OB` on battery, `LB` battery low, `FSD` forced shutdown in progress, often
with `CHRG` or `DISCHRG`; `RB` if the UPS wants a new battery. `OB LB` together is what upsmon
treats as critical.
