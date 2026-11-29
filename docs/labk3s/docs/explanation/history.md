# History

The cluster is older than everything managing it: its nodes report an age of a little over two years.

## k3s-ansible on the LAN

Until November 2026 a fork of k3s-ansible in `homelab-ansible` installed k3s, about 600 lines mostly of branches for distributions and install modes the homelab never used. Upgrades went through `k3s-upgrade.yml`, reboots through `k3s-reboot.yml` with `serial: 1`, and `k3s-reset.yml` ran the uninstall scripts. Node addresses and flannel were on the home LAN (`192.168.0.x`). k3s was on v1.31.1, past end of life.

## Buckle, 2026-11-17/18

The migration to Buckle ([`docs/buckle-migration.md`](https://github.com/SpechtLabs/homelab/blob/26d76a6/docs/buckle-migration.md)) replaced the fork with two small modules. Flags moved from `ExecStart` into `/etc/rancher/k3s/config.yaml`, the token juggling in `.service.env` went away, and an upgrade became a one-line bump of `k3s_version`. It migrated on the same k3s version first, then Renovate walked it one minor at a time: v1.31.14 and v1.32.13 on 2026-11-20, then v1.33.13, v1.34.13, v1.35.10, v1.36.6 and v1.37.2 by 2026-11-21. Minors now automerge only on Monday mornings, a week apart. The SQLite datastore stayed (one server, no etcd) until 2026-11-29. Reset wasn't ported, on purpose.

On 2026-11-24 Buckle 2.22.0 shipped node maintenance (SierraSoftworks/buckle#907, cedi's PR upstream): rollouts drain a node before a run that disrupts it. labk3s turned it on with `drain: disruptive` and the `canary`/`core`/`fleet` phases.

## Onto the tailnet, 2026-11-26

All in one night and the following afternoon, in this order:

| Time (CET) | Commit | Change |
|---|---|---|
| 00:52 | `6f7de17` | Additive grants for `tag:k3s-node`, ahead of the switch |
| 00:59 | `760a24a` | `node-ip` = tailnet IPv4, flannel on `tailscale0`, agents join through `svc:labk3s`; units wait for `tailscale0` |
| 01:00 | `a0fac78` | Temporarily: no `disrupts: node`, `k3s-agent` at `parallel: 4`, so the cluster isn't split between LAN and tailnet for half an hour |
| 01:12 | `28faf75` | Drains and one worker at a time again; all five nodes on tailnet addresses, DNS and the API working from a pod on every node |
| 01:54-02:11 | `164bf03`, `bb2c00b`, `0261e92` | The labk3s Argo CD's API and UI become `svc:labk3s-argocd-api` and `svc:lab-argocd` on the new `tailnet-ingress` ProxyGroup |
| 15:16 | `d62877d` | Lesson recorded: restart ceph-csi's node plugin after the nodes change address |
| 15:21 | `3ad28d7` | `advertise-address` = `svc:labk3s`'s VIP; all API traffic through the Service |
| 15:24 | `cb3b742` | The grant to `tag:k3s-server` goes; a test denies the nodes the server's port 6443 |

The one surprise came after the switch: "Ceph CSI — node plugin missing" fired because the node plugin, a hostNetwork pod, had read its node's LAN address at start and kept serving metrics there. Deleting the plugin pods one node at a time fixed it; RBD mappings survived. Buckle, even with no drains and `parallel: 4`, still moved about one node every 2 minutes, so the cluster ran mixed for roughly 10 minutes without visible harm.

Why the design ended up this way: [k3s over the tailnet](k3s-over-the-tailnet.md).

## From flannel to Cilium, 2026-11-28/29 {#flannel-to-cilium}

The cluster's pod network moved from k3s's flannel to Cilium 1.20.5 in one night, with downtime planned in. Cilium runs as the CNI only: Envoy can't start on the Pi 4 kernel, and kube-proxy stays ([Cilium as the CNI](cilium.md)). Times are UTC.

| Time | Commit | Change |
|---|---|---|
| 23:30 | k8s-deployment `b639627c` | `apps/cilium/cluster/labk3s` and the `cilium` Application, synced by hand only |
| 23:36 | `61bd32b`, `6740114` | tcp:4240 in `api:labk3s-node-mesh`; `flannel-backend: none` |
| 23:40-23:47 | | Buckle restarts k3s on the leader, worker4 and worker1; each goes `NotReady` (`cni plugin not initialized`). Pods keep running on flannel's leftover state, and Argo CD ends up `Pending` |
| 23:47 | | Cilium applied from the Mac (`kubectl apply --server-side --field-manager=argocd-controller`); the leader's agent can't create `cilium_vxlan` while `flannel.1` holds udp 8472 |
| 23:57 | | worker2's drain times out (no node can take its pods) and the rollout pauses; the four online nodes reboot |
| 00:10 | k8s-deployment `5f182070` | Nodes still `NotReady`: containerd uses `/etc/cni/net.d` without flannel, Cilium had written to k3s's paths. Fixed. worker2's agent then segfaults in its `config` init: one file of the image's unpacked layer on its SD card differs from worker1's. Its image is removed and pulled again |
| 00:50 | same | worker1's `config` init times out reaching `10.43.0.1` (a LAN source address on `tailscale0`); the agents now reach the API through `svc:labk3s`. All four online nodes `Ready`, every pod on a `10.42.x` address from Cilium, and the `cilium` Application synced automatically from here |
| 00:57 | `fc2f5a4` | Backstage's policy PR with tcp:4240 merged; Cilium's node health checks pass |

The downtime ran from about 23:40 to 00:50: an hour and ten minutes, most of it the two surprises in Cilium's Helm values. Both are written up in [Cilium as the CNI](cilium.md).

`clusterpi-worker3` was off the whole time (its PoE HAT is dead) and picks Cilium up when it comes back.

## From one server to three, 2026-11-29 {#ha-control-plane}

Until then `clusterpi-leader` was the whole control plane: one Pi with the API, the controllers and the SQLite datastore. Every reboot of it, for a kernel or a k3s upgrade, took the API away until it was back, and a dead disk there meant a restore from the nightly SQLite copy before anything could change again. On 2026-11-29 labk3s got three servers with k3s's embedded etcd ([The control plane](control-plane.md)). Times are UTC.

| Time | Commit | Change |
|---|---|---|
| about 15:08 | `f1c5f6e` | `clusterpi-leader` restarts with `cluster-init: true`. k3s logs "Migrating content from sqlite to etcd" and moves every key into a one-member etcd (3.7.1, inside k3s `v1.37.2+k3s1`). The same commit adds group `k3s-init`, the `k3s-svc` drain and advertise hooks, `parallel: 1` on `k3s-server`, the `etcd` and `svc-advertised` checks, etcd's metrics, and the nightly backup as an etcd snapshot |
| 15:09 | | The first `k3s-nightly` snapshot, taken by hand: 13.5 MB |
| 15:46 | `f65e08a` | `blade-pi1` and `blade-pi2` join `k3s-server`, `blade-pi3` and `blade-pi4` join `k3s-agent`; the `canary` phase goes. The blades' tags were set in the admin console just before, and the etcd grant went live with #32 |
| 15:48 | | `blade-pi2` joins etcd as a learner and is promoted: two voting members |
| 15:49 | | etcd has no leader for a few seconds. With two members both must agree, and the new one was still catching up. k3s on `clusterpi-leader` exits (its controller manager lost its lease) and systemd restarts it within 25 s |
| 15:52 | | `blade-pi1` joins: three members, quorum survives one loss from here on |
| 15:57 | | `blade-pi3` and `blade-pi4` Ready; the rollout completes at 15:58 |
| 16:05 to 16:15 | | clean-up of the 15:49 blip (below) |
| 16:16, 16:19 | | failover tests: k3s restarted on `blade-pi2`, then on `clusterpi-leader`, while `/readyz` was polled through `svc:labk3s` every second: no failed request either time. The controller-manager and scheduler leases moved to the blades |
| 16:25 | `80511ea` | `egress-selector-mode: disabled` on the servers (below). The rollout restarted all three servers one at a time, drained: 0 of 202 API probes through `svc:labk3s` failed |
| 16:35 to 16:45 | | the remaining stale clients restarted (below) |

The SQLite file from before the migration and the server token are kept on `clusterpi-leader`: `/var/backups/k3s/pre-etcd-2026-11-29.db` and `/var/backups/k3s/pre-etcd-server-token`.

**SQLite to etcd through `cluster-init`.** k3s converts a SQLite datastore when a server that has one starts with `cluster-init: true`. No export, no second cluster: the leader restarted and came back as an etcd member with the same objects, CA and tokens. From then on `cluster-init` is a no-op on it, and the other servers join it with `server:` pointing at `svc:labk3s`. Only the `k3s-init` server may ever have the flag ([why](control-plane.md#the-k3s-init-server)).

**Draining `svc:labk3s`.** The Service was already designed for more servers: each server with `tag:k3s-server` becomes one of its hosts. What it lacked was a health check. Tailscale sends a client to any host, and with one server that didn't matter, since a stopped server meant no API either way. With three, a client could land on the one server that's restarting while two others answer. So `k3s.service` now drains its server from the Service before k3s stops and advertises it again only once the local `/readyz` says `ok`.

**Why the blades.** The four blades are Compute Module 4s with 8 GB and NVMe roots. etcd waits for an fsync on every write, and NVMe does one in about 1.5 ms. Nothing else depended on the blades, which is why they had been Buckle's canary. `blade-pi1` and `blade-pi2` became the second and third servers, `blade-pi3` and `blade-pi4` workers. Their tags (`tag:k3s-node`, `tag:ceph-client`, and `tag:k3s-server` on the two servers) were set in the admin console; `compute-blade-agent` keeps running on them.

**The two-member moment.** Going from one member to three passes through two, and two members have no slack: both must agree on every write. When `blade-pi2` was promoted at 15:49 the cluster lost its leader for a few seconds and the leader's k3s restarted. The clients that were connected at that moment kept watches that never caught up: the Cilium agents on `clusterpi-leader`, `clusterpi-worker1` and `clusterpi-worker2` didn't learn about the blades (no VXLAN routes to their pods), and the kubelets on `clusterpi-worker1`, `-2` and `-4` stopped seeing pod changes (pods stuck `Terminating`, pods `Ready=False` that were running fine). Restarting those Cilium agents (`kubectl delete pod`), `k3s-agent` on the three workers (pods keep running, `KillMode=process`) and Argo CD's application controller fixed what showed. More turned up: the Tailscale operator still counted one of the two `tailnet-ingress` proxies (`svc:labk3s-argocd-api` lost its load-balancer status), and Alloy's metrics collector never discovered the blades. At 16:35 to 16:45 every pod that talks to the API and had started before 15:50 was restarted one by one (CoreDNS, the operators and controllers, kube-state-metrics, the Alloys, cert-manager, ceph-csi's provisioner, Argo CD); the ceph-csi node plugins and the Tailscale proxies were left alone. The two failover tests afterwards left no stale watches: with three members, a server restart never loses quorum. If a server is ever added again, expect the same at its promotion, or add it while nothing else changes and run the checks in [Check the pod network](../how-to/check-the-pod-network.md) afterwards.

**Kubelet traffic.** After the joins, `kubectl logs` and `exec` failed with 502 for some nodes, depending on which server answered. k3s's agent tunnels, which carry the apiserver's kubelet traffic by default, reach only one server here. `80511ea` turned them off for that traffic ([Kubelet traffic goes direct](control-plane.md#kubelet-traffic-goes-direct)).

**The canary phase went.** It ran the four blades first, all at once, because they carried nothing anything else needed. As two etcd members and two workers they now do. Since 2026-11-29 the phases are `core` then `fleet`, and the blades roll in `fleet` like any labk3s node: drained first, one server and one worker at a time.

## Envoy, the L7 proxy and the lab Gateway, 2026-11-29 {#lab-gateway}

Envoy needs a 48-bit address space and the Pi 4/CM4 kernel has 39 bits, so Cilium ran without its L7 proxy and no Envoy-based ingress was possible. In the evening of 2026-11-29 the user decided to fix that at the kernel rather than avoid Envoy. Times are UTC.

| Time | Commit | Change |
|---|---|---|
| 16:53 | | Envoy Gateway's Envoy tested on three node types: it aborts on a Pi 4 and a CM4 (`MmapAligned() failed`), runs on the Pi 5 |
| 17:00 to 18:15 | SpechtLabs/rpi-kernel | a public repo builds Raspberry Pi OS's own kernel package with `CONFIG_ARM64_VA_BITS_48` on GitHub Actions; Renovate follows the archive, each build key builds once (about 6 minutes with ccache, 31 cold) |
| 17:28 | | `blade-pi4` boots it once through `tryboot`; Envoy runs there |
| 18:17 to 18:49 | homelab `8b4db4c` | `modules/rpi-kernel` rolls it to the seven Pi 4/CM4 nodes, one server and one worker at a time, drained; 0 of 598 API probes fail |
| 19:12 | k8s-deployment `f787a7e9`, `95fca061` | Cilium's L7 proxy (`cilium-envoy`) on labk3s; the lab Gateway's apps: `cluster-issuer` (DNS-01), `external-dns`, `envoy-gateway` |
| 19:17 | homelab `9b869ec` | k3s's packaged Gateway API CRDs disabled: their admission policy refused Envoy Gateway's experimental channel |
| 19:42 | k8s-deployment `fce833f6` | external-dns filters on the zone; `*.lab.specht-labs.de` points at `svc:lab-gateway` |
| 19:50 | k8s-deployment `5d27d32d` | the labk3s Argo CD at `https://argo.lab.specht-labs.de`, TLS passthrough with a Let's Encrypt certificate |
| 19:52 | k8s-deployment `826ba83f` | labk3s's network policy set to render `toFQDNs` (`l7Proxy: true`) |
| 19:52 | k8s-deployment `750b2c0a` | Argo CD's `url` and Dex's callback move to `argo.lab.specht-labs.de`, after tsidp's client "Lab ArgoCD" learned the new callback |
| 19:54 | k8s-deployment `3bedd01c` | login through tsidp works on the new name; the Tailscale Ingress `argocd-server` goes, and `svc:lab-argocd` with it |
| 19:56 | k8s-deployment `aa2280e1` | Backstage reaches the labk3s Argo CD API through a new egress proxy to `svc:lab-gateway` (`host: argo.lab.specht-labs.de`, `secure: true`) |
| 19:58 | homelab `37a34b8` | `svc:lab-argocd`'s autoApprovers entry goes |
| 20:25 | k8s-deployment `a4948131` | `svc:labk3s-argocd-api` (Service `argocd-server-tailnet-svc`) is retired, after Backstage's Argo CD cards loaded through the Gateway; the `tailnet-ingress` ProxyGroup serves only `svc:lab-gateway` |

Why one entry point and how it's built: [The lab Gateway](lab-gateway.md). The kernel: [The 48-bit kernel](kernel-va48.md).

**The DNS proxy outage.** The `toFQDNs` render applied at 20:27 sent every pod's DNS through Cilium's DNS proxy, which got no answers back: DNS was down in labk3s from 20:27 to 20:39, Argo CD included. Both commits were reverted and the old policies applied by hand ([Cilium as the CNI](cilium.md#dns-proxy-outage)). labk3s's policy stays at `l7Proxy: false`; Cilium's L7 proxy itself stays on.
