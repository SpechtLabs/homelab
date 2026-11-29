# Blades

Hardware as read from the blades on 2026-11-26, roles and tailnet addresses as of 2026-11-29. Catalog entries: `resource:blade-pi1` to `blade-pi4` in [`catalog/hardware.yaml`](https://github.com/SpechtLabs/homelab/blob/main/catalog/hardware.yaml).

| Host | Module | RAM | NVMe | LAN IPv4 (DHCP) | Fan unit | Power | labk3s role (since 2026-11-29) | Tailnet IPv4 |
|------|--------|-----|------|-----------------|----------|-------|------|------|
| blade-pi1 | CM4 Rev 1.0 | 8 GB | 931.5 GB | 192.168.0.30 | smart | PoE+ | server, etcd member | 100.127.89.27 |
| blade-pi2 | CM4 Rev 1.1 | 8 GB | 465.8 GB | 192.168.0.182 | smart | PoE+ | server, etcd member | 100.105.166.24 |
| blade-pi3 | CM4 Rev 1.1 | 8 GB | 465.8 GB | 192.168.0.70 | smart | PoE+ | worker | 100.123.23.104 |
| blade-pi4 | CM4 Rev 1.1 | 8 GB | 465.8 GB | 192.168.0.169 | smart | PoE+ | worker | 100.97.100.127 |

The addresses come from DHCP and can change; `bladectl discover` and `tailscale status` show the current ones. Use the host names: `blade-piN` resolves on the LAN and over the tailnet (`blade-piN.sphinx-map.ts.net`).

Common to all four:

- SSH as `pi` (login shell fish). Raspberry Pi OS bookworm, kernel 6.12.115 (`rpt-rpi-v8`), root on the NVMe.
- Buckle group `blades` (from `host.facts.hardware.raspberry_pi.compute_module == true`), rollout phase `fleet`. Also `k3s-server` (blade-pi1, blade-pi2) or `k3s-agent` (blade-pi3, blade-pi4), selected by host id.
- Tailnet tags `tag:buckle-agent`, `tag:compute-blade`, `tag:k3s-node` and `tag:ceph-client` on all four, plus `tag:k3s-server` on blade-pi1 and blade-pi2. Set by hand in the admin console on 2026-11-29.
- Vars from [`vars/group-blades.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/group-blades.yaml): Alloy scrapes `rpi_exporter` on :9243 and `blade_exporter` (the agent) on :9666. On blade-pi1 and blade-pi2 it also scrapes etcd on 127.0.0.1:2381 (job `etcd`, `o11y_role_scrapes` for group `k3s-server`).
- PTP clients of timepi (eth0, PHC 0): see the [Timekeeping docs](https://backstage.k8s.specht-labs.de/docs/default/system/timekeeping/).
- Smart fan unit on UART5 (GPIO 12/13, `/dev/ttyAMA5`). One fan unit serves two blades and follows the higher of their two requests.
- The blade board has no ID EEPROM of its own; its fan unit and I2C appear only once the agent's overlays are in, which is why the group keys on the CM4.
