# Nodes

| Node | Hardware | Role | Buckle groups | Tailnet tags | Tailnet IPv4 |
|---|---|---|---|---|---|
| `clusterpi-leader` | Raspberry Pi 5 (8 GB), NVMe | server, etcd member, started etcd | `k3s-server`, `k3s-init` | `tag:buckle-agent`, `tag:ceph-client`, `tag:k3s-node`, `tag:k3s-server` | 100.92.89.43 |
| `blade-pi1` | Compute Module 4 (8 GB) on a compute blade, NVMe root | server, etcd member | `k3s-server` | `tag:buckle-agent`, `tag:compute-blade`, `tag:ceph-client`, `tag:k3s-node`, `tag:k3s-server` | 100.127.89.27 |
| `blade-pi2` | Compute Module 4 (8 GB) on a compute blade, NVMe root | server, etcd member | `k3s-server` | same as blade-pi1 | 100.105.166.24 |
| `clusterpi-worker1` | Raspberry Pi 4 Model B (8 GB) | agent | `k3s-agent` | `tag:buckle-agent`, `tag:ceph-client`, `tag:k3s-node` | 100.94.152.81 |
| `clusterpi-worker2` | Raspberry Pi 4 Model B (8 GB) | agent | `k3s-agent` | same as worker1 | 100.123.236.103 |
| `clusterpi-worker3` | Raspberry Pi 4 Model B (2 GB) | agent | `k3s-agent` | same as worker1 | 100.126.248.78 |
| `clusterpi-worker4` | Raspberry Pi 4 Model B (2 GB) | agent | `k3s-agent` | same as worker1 | 100.103.254.83 |
| `blade-pi3` | Compute Module 4 (8 GB) on a compute blade, NVMe root | agent | `k3s-agent` | `tag:buckle-agent`, `tag:compute-blade`, `tag:ceph-client`, `tag:k3s-node` | 100.123.23.104 |
| `blade-pi4` | Compute Module 4 (8 GB) on a compute blade, NVMe root | agent | `k3s-agent` | same as blade-pi3 | 100.97.100.127 |

Hardware from [`catalog/hardware.yaml`](https://github.com/SpechtLabs/homelab/blob/main/catalog/hardware.yaml). Groups from [`buckle.yaml`](https://github.com/SpechtLabs/homelab/blob/main/buckle.yaml):

| Group | Selector |
|---|---|
| `k3s-server` | `host.id in ["clusterpi-leader", "blade-pi1", "blade-pi2"]` |
| `k3s-agent` | `host.id like "clusterpi-worker*"`, or `host.id in ["blade-pi3", "blade-pi4"]` |
| `k3s-init` | `host.id == "clusterpi-leader"`: the server that started etcd ([The control plane](../explanation/control-plane.md#the-k3s-init-server)) |

The blades are also in the hardware group `blades` (any Compute Module). The workers' tags and addresses are as `tailscale status` showed them on 2026-11-26; the blades' tags were set in the admin console on 2026-11-29. Addresses are the nodes' `INTERNAL-IP`; the source of truth is `kubectl --context labk3s get nodes -o wide` or the admin console.

The four blades joined labk3s on 2026-11-29. `compute-blade-agent` still runs on them (the [Compute blades docs](https://backstage.k8s.specht-labs.de/docs/default/system/compute-blades/) cover the fan units and that agent).

## Out of service

On 2026-11-29 `clusterpi-worker3` was tainted `node.kubernetes.io/out-of-service` (dead PoE HAT, since 2026-11-28) and `clusterpi-worker2` was cordoned (its SD card corrupted unpacked image layers). The current list, and how to bring them back: [Take a node out of service](../how-to/take-a-node-out-of-service.md#nodes-out-of-service-now).

## Software

As of 2026-11-26 every clusterpi node ran k3s `v1.37.2+k3s1` on Debian 12 (bookworm), kernel `6.12.115`, containerd `2.3.7-k3s1`. The blades run Raspberry Pi OS bookworm and the same k3s. Since 2026-11-29 the Pi 4 and CM4 nodes boot `6.12.115-1.rpt1-rpi-v8-va48`, the stock kernel rebuilt with 48-bit virtual addresses ([The 48-bit kernel](../explanation/kernel-va48.md)); `clusterpi-leader` keeps the stock `6.12.115+rpt-rpi-2712`. etcd is 3.7.1, built into k3s. The k3s version comes from `k3s_version`; the leader's kernel from the nightly upgrades, the other nodes' from `rpi_kernel_va48_version`. The pod network is Cilium 1.20.5 since 2026-11-29 ([Cilium as the CNI](../explanation/cilium.md)).

## Login

SSH as `pi@<node>` over Tailscale SSH; the login shell is fish, so wrap POSIX commands in `bash -c '...'`. `group:admins` and the jumphost may log in as any user including root; `group:sre` as any user including root, always in check mode (re-authenticate every 8 h).

## Buckle actions on the nodes

| Action | Where | What |
|---|---|---|
| `k3s-agent: reboot` | workers | Reboot, `delay: 5s`, `timeout: 10m`, asks for a note |
| `base: reboot` | every host | Same, for any host; the way to reboot a server by hand |
| `base: upgrade` | every host | `apt upgrade` with autoremove, reboots if required |
| `base: reboot-if-required` | every host | Reboots only when a newer kernel is installed but not running |

Run from the host's page in the Buckle UI, they don't drain the node (see [Drain and reboot a node](../how-to/drain-and-reboot-a-node.md)).
