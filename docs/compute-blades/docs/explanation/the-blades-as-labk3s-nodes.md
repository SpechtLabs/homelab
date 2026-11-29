# The blades as labk3s nodes

Since 2026-11-29 all four blades are nodes of labk3s, the k3s cluster at home. blade-pi1 and blade-pi2 are k3s servers, each with an etcd member, next to clusterpi-leader (etcd needs an odd number of members, and three keep quorum with one down); blade-pi3 and blade-pi4 are workers. compute-blade-agent still runs on all four and does what it did before ([What the agent does](what-the-agent-does.md)).

Before that date the blades carried nothing else depended on, and Buckle used them as its `canary` phase: every rollout ran on them first. That phase is gone. A blade now rolls out in `fleet` like any other labk3s node, drained first when the run disrupts it.

## What runs on a blade

| | blade-pi1, blade-pi2 | blade-pi3, blade-pi4 |
|---|---|---|
| Role in labk3s | server and etcd member | worker |
| Buckle groups | `blades`, `k3s-server` | `blades`, `k3s-agent` |
| k3s unit (module) | `k3s.service` (`k3s-server`) | `k3s-agent.service` (`k3s-agent`) |
| `svc:labk3s` | one of its hosts while the local API answers `/readyz` | reaches the API through it |
| Tailnet tags | `tag:buckle-agent`, `tag:compute-blade`, `tag:k3s-node`, `tag:k3s-server`, `tag:ceph-client` | `tag:buckle-agent`, `tag:compute-blade`, `tag:k3s-node`, `tag:ceph-client` |
| Alloy scrapes | `rpi_exporter`, `blade_exporter`, `etcd` (127.0.0.1:2381) | `rpi_exporter`, `blade_exporter` |

On every blade, labk3s schedules Cilium's agent and ceph-csi's node plugin (both DaemonSets), so the blade needs `tag:ceph-client` to reach the Ceph mons and OSDs. The tags were set by hand in the admin console on 2026-11-29; `modules/tailscale` never touches tags.

The cluster side (etcd, `svc:labk3s`, joining and restoring servers) is in the labk3s docs: [The control plane](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/explanation/control-plane/) and [Nodes](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/reference/nodes/).

## What it changes for the blades

- **Not all four at once.** In `fleet`, `k3s-server` and `k3s-agent` are `parallel: 1`, and a module's limit counts every host that runs it while that host's plan changes anything. A change to compute-blade-agent therefore reaches one server blade and one worker blade at a time, sharing those slots with clusterpi-leader and clusterpi-worker1..4.
- **Drains around reboots.** A run that reboots a blade, or changes `k3s-server` or `k3s-agent` on it, cordons and drains the node first and uncordons it once the host is healthy. A change to compute-blade-agent alone doesn't drain: the module isn't marked `disrupts: node`, and restarting the agent doesn't touch k3s.
- **One server down at a time.** etcd keeps quorum with two of its three members. blade-pi1, blade-pi2 and clusterpi-leader are those three: with any two of them off, the API stops. Take one server down at a time ([Power a blade off and on](../how-to/power-a-blade-off-and-on.md)).
- **A down blade is a down node.** The blade alerts fire as before, and for blade-pi1 or blade-pi2 also `labk3s — etcd member missing` after 10 minutes ([labk3s alerts](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/how-to/respond-to-a-labk3s-alert/#etcd-member-missing)).

The blades' own required health checks (`agent`, `packaged-binary`, `metrics`, `api-certificate`) still gate a rollout; with no canary phase, a failure pauses it in `fleet`, after `core` has already applied the revision.
