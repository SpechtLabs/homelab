# k3s configuration

Flags live in k3s's own config file, `/etc/rancher/k3s/config.yaml` (mode 0600, written by Buckle from a template), not on `ExecStart`.

## Servers (`clusterpi-leader`, `blade-pi1`, `blade-pi2`)

From [`modules/k3s-server/files/config.yaml.j2`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-server/files/config.yaml.j2), the same on all three except the first key:

| Key | Value | From |
|---|---|---|
| `cluster-init` | `true`, only on the server in `k3s-init` (`clusterpi-leader`) | group `k3s-init` |
| `server` | `https://labk3s.sphinx-map.ts.net:6443`, on every other server | vars `k3s_service` + `tailnet` |
| `token` | `K3S_TOKEN` | Buckle secret, `/etc/buckle/secrets/K3S_TOKEN` on isa; changing it breaks node joins, and etcd's bootstrap data is encrypted with it |
| `data-dir` | `/var/lib/rancher/k3s` | |
| `node-ip` | the host's tailnet IPv4 | fact `host.facts.tailscale.ips[0]` |
| `advertise-address` | `100.67.145.122` | var `k3s_service_ip`, `svc:labk3s`'s VIP, on every server |
| `flannel-backend` | `none` | Cilium is the CNI; agents take it from the server |
| `egress-selector-mode` | `disabled` | the apiserver dials kubelets directly on tcp:10250 instead of through k3s's agent tunnels ([why](../explanation/control-plane.md#kubelet-traffic-goes-direct)) |
| `tls-san` | `labk3s.sphinx-map.ts.net` | vars `k3s_service` + `tailnet` |
| `disable` | `traefik`, `gateway-api-crd` | var `k3s_disable`; k3s's Gateway API CRDs (standard channel, with a policy that refuses the experimental one) make way for Envoy Gateway's |
| `disable-network-policy` | `true` | var `k3s_disable_network_policy` |

`cluster-init` started etcd on `clusterpi-leader` on 2026-11-29 and is a no-op on every start since, because the member's data is there. A server with `server:` joins through `svc:labk3s` on its first start; after that it starts from its own member data and `server:` only says where to ask. Never set `cluster-init` on a second server: one that starts with it and no data founds a new, empty cluster ([The control plane](../explanation/control-plane.md#the-k3s-init-server)).

### Datastore

| What | Value |
|---|---|
| Datastore | k3s's embedded etcd 3.7.1 (in k3s `v1.37.2+k3s1`), one member per server, since 2026-11-29 about 15:08 UTC. SQLite through kine before |
| Member data | `/var/lib/rancher/k3s/server/db/etcd` |
| Member names | the node name plus a suffix, e.g. `clusterpi-leader-b8bd7662` |
| Client URL | `https://<tailnet IP>:2379` and `https://127.0.0.1:2379` |
| Peer URL | `https://<tailnet IP>:2380` |
| Metrics | `http://127.0.0.1:2381` only, scraped by the server's Alloy as `job="etcd"` (var `o11y_role_scrapes`, set for `k3s-server` in `buckle.yaml`) |
| Heartbeat, election timeout | 500 ms, 5 s |
| Quota | 2 GiB |
| k3s's own snapshots | on every server at 00:00 and 12:00, 5 kept, in `/var/lib/rancher/k3s/server/db/snapshots` |
| Nightly backup | `nas-backup` on the `k3s-init` server, entry `k3s` in [`vars/backups.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/backups.yaml) (`kind: etcd`); details in [Restore etcd from a snapshot](../how-to/restore-etcd.md#where-the-snapshots-are) |
| Kept from the migration | `/var/backups/k3s/pre-etcd-2026-11-29.db` (the SQLite datastore) and `/var/backups/k3s/pre-etcd-server-token` on `clusterpi-leader`, root-only, never pruned; delete them when they're no longer wanted |

### Files and units

| File | What |
|---|---|
| `/etc/systemd/system/k3s.service` | `ExecStart=/usr/local/bin/k3s server`, plus the `k3s-svc` hooks below |
| `/usr/local/sbin/k3s-svc` | from [`k3s-svc.j2`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-server/files/k3s-svc.j2): takes this server in and out of `svc:labk3s` |
| `/etc/rancher/k3s/k3s.yaml` | the admin kubeconfig, which Buckle's `labk3s` cluster executor uses too |

The unit's hooks, each with `-` so a failure never fails the unit:

| Hook | Runs | Does |
|---|---|---|
| `ExecStartPost` | `k3s-svc advertise` | waits up to 5 minutes for the local `/readyz`, then `tailscale serve advertise svc:labk3s`. A server whose API isn't ready stays drained |
| `ExecStop` | `k3s-svc drain` | `tailscale serve drain svc:labk3s`, then 5 s for the tailnet's clients to see it |
| `ExecStopPost` | `k3s-svc drain` | the same after k3s stops or dies |

A drained host keeps its existing connections and gets no new ones. `tailscale debug prefs | grep -A3 AdvertiseServices` lists `svc:labk3s` while the server is advertised. The serve config itself (tcp:6443 to `localhost:6443`) stays either way; task `svc-k3s` writes it.

## Agents (`clusterpi-worker1..4`, `blade-pi3`, `blade-pi4`)

From [`modules/k3s-agent/files/config.yaml.j2`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-agent/files/config.yaml.j2):

| Key | Value |
|---|---|
| `server` | `https://labk3s.sphinx-map.ts.net:6443` (vars `k3s_server`, `k3s_api_port`) |
| `token` | `K3S_TOKEN` |
| `data-dir` | `/var/lib/rancher/k3s` |
| `node-ip` | the host's tailnet IPv4 (`host.facts.tailscale.ips[0]`) |

Unit: `/etc/systemd/system/k3s-agent.service` (`ExecStart=/usr/local/bin/k3s agent`).

## Both

| What | Value |
|---|---|
| Binary | `/usr/local/bin/k3s`, GitHub release `k3s-io/k3s` at `k3s_version` (asset `k3s-arm64`, checksummed) |
| Version | `k3s_version` in [`vars/versions.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/versions.yaml) (`v1.37.2+k3s1` on 2026-11-26) |
| sysctls | `net.ipv4.ip_forward=1`, `net.ipv6.conf.all.forwarding=1` |
| Unit start | waits up to 120 s for `tailscale0` to have a `100.x` IPv4, loads `br_netfilter` and `overlay`; `Restart=always`, `KillMode=process` (pods keep running through a k3s restart) |
| Optional env | `/etc/default/k3s` or `/etc/default/k3s-agent` (`EnvironmentFile=-`) |
| Leftovers removed | `/etc/systemd/system/k3s*.service.env`, `/usr/local/bin/k3s-install.sh` (from k3s-ansible) |
| Still on disk | `k3s-killall.sh`, `k3s-uninstall.sh` (server), `k3s-agent-uninstall.sh` (agents) in `/usr/local/bin`, from the old installer |

A change to the template, the unit or the binary notifies the `restart` handler: `systemctl daemon-reload && systemctl restart k3s` on a server, `systemctl restart k3s-agent` on an agent. On a server, task `k3s-stale-unit` does the same whenever systemd reports `NeedDaemonReload` for `k3s`, so a run that stopped before its handler fired doesn't leave k3s on the old unit.

`k3s-server` has `parallel: 1`: one server changes at a time, a reboot included, so etcd always has two of three members. `k3s-agent` has `parallel: 1` too ([Buckle settings](buckle-settings.md#module-ordering-and-limits)).

## Health checks

From the modules' `health:` blocks; Buckle runs them after every apply and a failing required one pauses the rollout.

| Module | Check | Required | Passes when |
|---|---|---|---|
| `k3s-server` | `unit` | yes | `k3s` active for at least 60 s |
| | `kubelet` | yes | `http://127.0.0.1:10248/healthz` returns 200 with `ok` |
| | `apiserver` | yes | `k3s kubectl get --raw /readyz` prints `ok` |
| | `etcd` | yes | `k3s kubectl get --raw /readyz/etcd` prints `ok`: this member is in the cluster and it has a leader |
| | `svc-api` | no | the same through `https://labk3s.sphinx-map.ts.net:6443` (checks the certificate name) |
| | `svc-ip` | no | `getent ahostsv4 labk3s.sphinx-map.ts.net` returns `k3s_service_ip` |
| | `svc-advertised` | no | `tailscale debug prefs` lists `svc:labk3s` under `AdvertiseServices` (`k3s-svc advertise` ran) |
| | `nodes-ready` | no | every node `Ready`, except nodes tainted `node.kubernetes.io/out-of-service` |
| `k3s-agent` | `unit` | yes | `k3s-agent` active for at least 60 s |
| | `kubelet` | yes | as on the servers |
| `argocd-seed` | `argocd-server` | no | Deployment `argocd/argocd-server` has an available replica |

## Argo CD seed

[`modules/argocd-seed`](https://github.com/SpechtLabs/homelab/blob/main/modules/argocd-seed/module.yaml), only on the `k3s-init` server (`clusterpi-leader`):

| Var | Value |
|---|---|
| `argocd_seed_repo` | `https://github.com/SpechtLabs/k8s-deployment.git` |
| `argocd_seed_ref` | `main` (cloned once, `update: false`) |
| `argocd_seed_overlay` | `apps/argocd/cluster/labk3s` |
| `argocd_seed_dir` | `/var/lib/argocd-seed` (tools, checkout, `age.key` from `ARGOCD_AGE_KEY`) |
| `argocd_seed_kustomize_version`, `_helm_version`, `_ksops_version` | in `vars/versions.yaml`; keep in step with k8s-deployment's `.mise.toml` |

The seed applies only when the API answers that `argocd/argocd-server` doesn't exist. A failed or slow query counts as "leave it".

Before Argo CD it seeds the CNI: `apps/cilium/cluster/labk3s` from the same checkout, only when the API answers that `kube-system/cilium` (the agent DaemonSet) doesn't exist. Argo CD's pods can't start without it ([Cilium as the CNI](../explanation/cilium.md)).
