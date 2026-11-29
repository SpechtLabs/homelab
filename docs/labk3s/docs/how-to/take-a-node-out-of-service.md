# Take a node out of service

Use this when a node will be gone for longer than a reboot: dead hardware waiting for parts, or a node you don't trust to run new work. There are two levels. Pick by whether the Pi is still running.

| The node is | Do | Effect |
|---|---|---|
| off, and stays off (dead PSU or PoE HAT, failed board) | taint it `node.kubernetes.io/out-of-service` | Kubernetes force-deletes its pods and detaches their volumes, DaemonSets stop placing pods there, and the labk3s alerts leave it out |
| running, but suspect (a disk that corrupts data, flaky RAM) | cordon it, with an annotation saying why | nothing new schedules there; its DaemonSet pods keep running and it stays in every alert |

This page is for workers. A dead server is also a missing etcd member, and the cluster has no member to spare until it's replaced: [Replace or re-create a server](replace-or-re-create-the-server.md).

**Before you start:** [kubectl access](get-kubectl-access.md). Check the node really is down before you taint it: `tailscale status | grep <node>` says `offline`, and the switch port shows no link (the [fleet docs](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/) have the PoE port map). The taint tells Kubernetes the node's workloads are gone. If it's actually still running them, you get the same pod twice.

## Mark a dead node

```sh
export KUBECONFIG=~/.kube/configs/labk3s
kubectl --context labk3s taint node clusterpi-worker3 node.kubernetes.io/out-of-service=nodeshutdown:NoExecute
```

What follows on its own:

- The pods that were on it are deleted without waiting for the kubelet, and ceph-csi detaches their RBD volumes. Deployments and StatefulSets start replacements elsewhere.
- No DaemonSet places a pod there. Cilium's agent tolerates every NoSchedule taint but only the usual NoExecute ones (`not-ready`, `unreachable`), so it stays off too ([Cilium as the CNI](../explanation/cilium.md)).
- *labk3s — node NotReady*, *labk3s — pod not ready* and *Ceph CSI — node plugin missing* skip nodes with this taint (`kube_node_spec_taint{key="node.kubernetes.io/out-of-service"}`). The host's own alerts don't: Buckle and the node exporter still see it as down.

Don't delete the Node object instead. That works too (k3s re-registers it when it boots, and its node password stays in `kube-system`), but the taint keeps the node's history and says why it's gone.

## Cordon a suspect node

```sh
kubectl --context labk3s cordon clusterpi-worker2
kubectl --context labk3s annotate node clusterpi-worker2 \
  homelab.specht-labs.de/cordon-reason="SD card wrote zeros into image layers; replace it first" --overwrite
```

Running pods stay put. To move them off too, drain it: [Drain and reboot a node](drain-and-reboot-a-node.md), without the reboot.

!!! warning "A rollout lifts the cordon"
    A rollout that drains the node (`maintenance: drain: disruptive`) cordons it and uncordons it once its health checks pass (buckle-kube's `uncordon` in `nodes.rs`), whether or not it was cordoned before. After a rollout that touched the node, check `kubectl --context labk3s get node <node>` and cordon it again if needed.

## Bring it back

Once the hardware is fixed and the Pi has booted:

```sh
kubectl --context labk3s taint node clusterpi-worker3 node.kubernetes.io/out-of-service-
kubectl --context labk3s uncordon clusterpi-worker2
kubectl --context labk3s annotate node clusterpi-worker2 homelab.specht-labs.de/cordon-reason-
```

A Pi with a new SD card is a new install: enrol it again as in [Add a worker](add-a-worker.md), under the same name. Its node object and password are still there, so it rejoins as the same node.

## Check it worked

```sh
kubectl --context labk3s get nodes
kubectl --context labk3s get pods -A -o wide --field-selector spec.nodeName=clusterpi-worker3
```

A tainted node lists no pods. A cordoned one shows `SchedulingDisabled`. After bringing a node back, it's `Ready` without `SchedulingDisabled`, and a Cilium agent and a ceph-csi node plugin run on it.

## Nodes out of service now

| Node | Since | State | Why |
|---|---|---|---|
| `clusterpi-worker3` | 2026-11-28 | tainted out-of-service | PoE HAT dead, no power on switch port 12 |
| `clusterpi-worker2` | 2026-11-29 | cordoned | its SD card (SanDisk 32 GB, 1.3 TB written) twice wrote 8 MiB of zeros into an unpacked image layer, with nothing in the kernel log; the Cilium agent and operator segfaulted until their images were pulled again |

Keep this table current when you take a node out or bring one back.
