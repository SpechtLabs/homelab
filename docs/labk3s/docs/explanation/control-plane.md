# The control plane

Since 2026-11-29 labk3s has three k3s servers: `clusterpi-leader`, `blade-pi1` and `blade-pi2`. Each runs the API server, the scheduler, the controllers and a member of k3s's embedded etcd, which holds every object in the cluster. Before that, `clusterpi-leader` alone was the control plane, with SQLite as the datastore. The settings are in [k3s configuration](../reference/k3s-configuration.md#servers-clusterpi-leader-blade-pi1-blade-pi2); how the change went is in the [history](history.md#ha-control-plane).

## Three members and quorum

etcd writes only what a majority of its members agree on. With three members the majority is two, so one member may be down and the cluster carries on: the API answers, writes succeed, pods get scheduled. With two members down, the one left has no majority. It can't elect a leader, etcd stops accepting writes, and the API stops with it. The pods already running keep running, because the kubelets and containerd don't need the API for that, but nothing can change.

So the rule for labk3s is: never more than one server down at a time. Buckle enforces it for rollouts ([When a server reboots](#when-a-server-reboots)); for anything done by hand, it's on you.

## Why three, not two or four

The majority of two members is two. Two servers can't lose either one, so they're worse than a single server: twice the hardware that can fail, and either failure stops the API.

The majority of four is three. Four servers survive one failure, the same as three, and every write has to reach one more member. An odd number is the point where another member buys another failure: five would survive two. Three is the smallest count that survives one.

etcd waits for a write-ahead-log fsync on every write, so a slow disk slows the whole cluster and costs leader elections. All three servers run from NVMe; the *etcd disk slow* alert fires above 100 ms at the 99th percentile, and NVMe does about 1.5 ms.

## The k3s-init server

One server started etcd. On 2026-11-29 `clusterpi-leader` was restarted with `cluster-init: true`, k3s migrated the SQLite datastore into a new etcd with itself as the only member, and the blades joined it later. That server is the Buckle group `k3s-init`. It alone has `cluster-init: true` in its config; every other server has `server: https://labk3s.sphinx-map.ts.net:6443` and joins through `svc:labk3s` on its first start. After that first start every server, `k3s-init` included, starts from its own member data in `/var/lib/rancher/k3s/server/db/etcd`, and `cluster-init` is a no-op.

The danger is a server that has `cluster-init` and no etcd data. k3s then does what the flag says: it founds a new cluster, empty, with itself as the only member. Its API answers through `svc:labk3s` next to the real cluster's servers, so a client lands on one or the other. That's why:

- `cluster-init` is never on a second server. The `k3s-init` selector is one `host.id`.
- A `clusterpi-leader` re-installed with an empty disk must not stay in `k3s-init`. Move `k3s-init` to another live server first (on a server that has data, `cluster-init` is a no-op), or take the leader out of the group, so the new install joins like the others. [Replace or re-create a server](../how-to/replace-or-re-create-the-server.md) has the steps.

`k3s-init` also runs the two things that must happen once per cluster: `argocd-seed` and the nightly `k3s` backup.

## How svc:labk3s reaches a server

`svc:labk3s` has one host per server: every server runs `tailscale serve --service=svc:labk3s --tcp=6443 tcp://localhost:6443`, and the Service's autoApprover approves any host tagged `tag:k3s-server`. A client connecting to `100.67.145.122:6443` lands on one of those hosts. `advertise-address` is that VIP on every server, so the in-cluster `kubernetes` endpoint, the agents' load balancers and the pods all go through the Service too.

Tailscale doesn't health-check a Service's hosts. Without help, a client could land on a server whose k3s is stopped or still starting and get a refused connection. So `k3s.service` takes its server in and out of the Service with `/usr/local/sbin/k3s-svc`:

- `ExecStop` and `ExecStopPost` run `k3s-svc drain`: `tailscale serve drain svc:labk3s`, then 5 s for the tailnet's clients to see it. A drained host keeps its existing connections and gets no new ones.
- `ExecStartPost` runs `k3s-svc advertise`: it waits up to 5 minutes for the local `/readyz`, then `tailscale serve advertise svc:labk3s`. A server whose API never gets ready stays drained.

The `svc-advertised` check in Buckle (not required) says whether a server is advertised.

## Kubelet traffic goes direct

`kubectl logs`, `exec`, `port-forward` and the metrics API reach a node's kubelet through an apiserver. By default k3s routes that through tunnels: each agent opens one to every server it knows, and the apiserver uses the tunnel of the node it wants. A labk3s agent knows only `svc:labk3s`, so it opens one tunnel, to whichever server Tailscale picked. With three servers, each apiserver had tunnels to some nodes only, and answered 502 for the rest (`proxy error from 127.0.0.1:6443 while dialing <node>:10250`); found on 2026-11-29 right after the blades joined.

The servers therefore run with `egress-selector-mode: disabled`: every apiserver dials `node-ip:10250` itself. The tailnet already allows that (`api:labk3s-node-mesh`, tcp:10250 between `tag:k3s-node`), and calls to pod addresses (webhooks, `metrics-server`) go through Cilium from the server's host, as they did before.

## When a server reboots

A reboot or a change to `k3s-server` in a rollout goes like this:

1. The rollout reaches the server in the `fleet` phase. `k3s-server` has `parallel: 1`, so no other server is changing at the same time.
2. labk3s's `maintenance` cordons the node and evicts its pods (`drain: disruptive`, `deadline: 10m`).
3. k3s stops. `k3s-svc drain` takes the server out of `svc:labk3s` first; new API connections go to the other two servers.
4. etcd has two of three members and keeps quorum. If the stopped member was the leader, the other two elect a new one within the 5 s election timeout, and writes wait that long.
5. The server comes back, k3s starts and its member catches up. Once `/readyz` says `ok`, `k3s-svc advertise` puts it back into the Service.
6. Buckle runs the health checks: `unit` (active for 60 s), `kubelet`, `apiserver`, `etcd` (`/readyz/etcd` prints `ok`), then the non-required ones. The node is uncordoned and the next server may go.

A reboot from a host's page in Buckle runs outside a rollout: no drain, and no `parallel` limit. Before rebooting a server that way, check that the other two are healthy ([Drain and reboot a node](../how-to/drain-and-reboot-a-node.md)).

## Where the backups come from

Every member holds the whole datastore, so there are two sources of snapshots:

| Snapshot | Taken by | Where | Kept |
|---|---|---|---|
| k3s's scheduled snapshots | k3s on every server, 00:00 and 12:00 | `/var/lib/rancher/k3s/server/db/snapshots` on each server | 5 |
| `k3s-nightly-*` | `nas-backup` on the `k3s-init` server, 02:00 Europe/Berlin (`k3s etcd-snapshot save --name k3s-nightly`) | the same directory (5 kept), copied to `/var/backups/k3s/k3s-nightly-<date>.db` and to the NAS folder `k3s` | 3 days local, 14 days on the NAS |

The first nightly snapshot ran by hand on 2026-11-29 at 16:09 CET: `k3s-nightly-clusterpi-leader-1795964957`, 13.5 MB. A snapshot carries the cluster's bootstrap data (CA and service-account keys) encrypted with the token, so it opens only with `K3S_TOKEN`. How to use one: [Restore etcd from a snapshot](../how-to/restore-etcd.md).
