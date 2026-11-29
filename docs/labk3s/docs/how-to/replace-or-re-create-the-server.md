# Replace or re-create a server

Use this when one of the three servers (`clusterpi-leader`, `blade-pi1`, `blade-pi2`) is dead or has to move to new hardware, and the other two still run. etcd keeps quorum with two members, so the cluster stays up the whole time. If two or three servers are gone, start with [Restore etcd from a snapshot](restore-etcd.md).

**Before you start:** [kubectl access](get-kubectl-access.md), SSH to the servers, and the Buckle UI. Check that the two remaining servers are healthy:

```sh
export KUBECONFIG=~/.kube/configs/labk3s
kubectl --context labk3s get nodes
ssh pi@blade-pi1 "bash -c 'sudo k3s kubectl get --raw /readyz/etcd'"
```

Both servers `Ready`, and `ok` from each. While one server is missing, etcd has no member to spare: don't reboot or change another server until the replacement has joined. Know which server is in `k3s-init` (`clusterpi-leader` on 2026-11-29; the selector is in [`buckle.yaml`](https://github.com/SpechtLabs/homelab/blob/main/buckle.yaml)).

!!! danger "`cluster-init` and an empty disk"
    The `k3s-init` server's config has `cluster-init: true` and no `server:`. If that server starts with no etcd data, it founds a new, empty cluster instead of joining the old one, and serves it through `svc:labk3s` next to the real one. A re-installed server must never be in `k3s-init` on its first start ([The control plane](../explanation/control-plane.md#the-k3s-init-server)).

!!! warning "Unverified"
    No server has been replaced on labk3s yet. The steps follow the k3s documentation and the config in this repo.

## Steps

1. **If the server is the `k3s-init` one, take it out of `k3s-init` first.** Moving `k3s-init` to another server changes that server's config and restarts its k3s. With all three servers up that's an ordinary drained restart. With one server already dead it leaves a single member running, and etcd stops until the restart is done. So:

    - **The old server still runs** (planned move): point `k3s-init` at another server in `buckle.yaml` while all three are healthy, for example `k3s-init: 'host.id == "blade-pi1"'`. On `blade-pi1` the config switches from `server:` to `cluster-init: true`, a no-op on a server with data, and k3s restarts once.
    - **The old server is dead:** change the selector so it matches no host, for example `k3s-init: 'false'`. No live server's config changes. Until you set it again, `argocd-seed` and the nightly `k3s` backup don't run; k3s's own snapshots on the two live servers carry on.

    Push it and let the rollout apply it. Skip this step for any other server.
2. **Remove the dead node.** k3s removes its etcd member with it:

    ```sh
    kubectl --context labk3s delete node blade-pi2
    ```

    Afterwards *labk3s — etcd member missing* keeps firing (two of three members report) until the replacement is in.
3. **Prepare the new device.** Give it the old tailnet name, and the tags in the admin console (Machines > the device > Edit ACL tags): `tag:buckle-agent`, `tag:k3s-node`, `tag:k3s-server`, `tag:ceph-client`, plus `tag:compute-blade` on a blade ([Nodes](../reference/nodes.md)). The old device has to be gone first: two devices can't hold the same name. If you reuse the old disk, move its etcd data aside before k3s starts: `sudo mv /var/lib/rancher/k3s/server/db/etcd /var/lib/rancher/k3s/server/db/etcd.old`. A removed member can't rejoin with its old data.
4. **Enrol it in Buckle** ([fleet docs](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/)) and let the rollout run. `k3s-server` writes a config with `server: https://labk3s.sphinx-map.ts.net:6443` and the same `K3S_TOKEN`, k3s joins through `svc:labk3s` and adds itself as a member, and `k3s-svc advertise` puts it into the Service once its `/readyz` says `ok`.
5. **Set `k3s-init` again** if step 1 emptied it. Once the new server has passed its `etcd` check it has data, `cluster-init` on it is a no-op, and its k3s restarts once with all three members up. Any one live server will do; it doesn't have to be `clusterpi-leader`.

The cluster's state, CA and tokens live in etcd and survive, so the admin kubeconfig, TKA's `caData` and Backstage's Argo CD token keep working.

## Check it worked

```sh
kubectl --context labk3s get nodes
ssh pi@blade-pi2 "bash -c 'sudo k3s kubectl get --raw /readyz/etcd; sudo buckle health | grep k3s-server'"
```

Three servers `Ready`, `ok` from the new one, and its `k3s-server` checks pass, `etcd` and `svc-advertised` included. *labk3s — etcd member missing* returns to Normal once all three members report with a leader.

## If it didn't

- **k3s on the new server keeps restarting:** `journalctl -u k3s -n 100 --no-pager` on it. A timeout to `labk3s.sphinx-map.ts.net:6443` is a missing `tag:k3s-node`; a timeout on 2380 or 2379 to the other servers is a missing `tag:k3s-server` or a grant that isn't live yet. An auth error means the token.
- **It came up alone, with no other nodes:** it started with `cluster-init` and no data, and founded a new cluster. Stop k3s on it at once (`sudo systemctl stop k3s`), take it out of `k3s-init`, move `/var/lib/rancher/k3s/server/db/etcd` aside and start it again so it joins.

## If all three servers are gone

Restore from a snapshot: [Restore etcd from a snapshot](restore-etcd.md#full-restore-from-a-snapshot). The nightly copies are on the NAS as well as on the servers.

Without any snapshot, labk3s is a new cluster with the same name. The first server that starts must be the `k3s-init` one (it starts etcd), and the others join it. Buckle brings up k3s, Cilium, Argo CD and the root Application on an empty API as for a [reset](reset-k3s.md).

!!! warning "Unverified: everything after a fresh datastore"
    None of this has been done on labk3s. From the config, expect at least these to break and need fixing by hand:

    - **The workers.** They hold the old cluster's CA and node credentials under `/var/lib/rancher/k3s/agent`. Whether they rejoin with the same `K3S_TOKEN` or need a [reset](reset-k3s.md) first isn't known.
    - **TKA.** `caData` in [`tka-config.patch.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/tka/cluster/labk3s/tka-config.patch.yaml) is the old cluster's CA (`k3s-server-ca@1730506209`); put the new one there. The `apiEndpoint`, `svc:labk3s`, stays.
    - **Backstage's Argo CD cards.** The labk3s `backstage` account's token (`ARGOCD_LABK3S_TOKEN`, `apps/backstage/cluster/specht-labs/argocd.secret.yaml` in k8s-deployment) belongs to the old Argo CD.
    - **The Tailscale operator's devices.** Its proxies' state lived in Secrets in the old cluster. New proxies join as new devices; whether `svc:lab-gateway` keeps its VIP isn't known. If it doesn't, the `*.lab.specht-labs.de` records must follow: the VIP is pinned in `external-dns.kubernetes.io/target` on `envoy-gateway-system/lab-gateway-tailnet`.
    - **Volumes.** The RBD images stay in Ceph's `k3s` pool, but the PV objects that pointed at them are gone, and `ceph-rbd` has `reclaimPolicy: Delete`.
    - **Your admin kubeconfig.** A new datastore means a new CA and new client certificates ([Get kubectl access](get-kubectl-access.md)).

In-cluster `*.ts.net` lookups survive: CoreDNS forwards `ts.net` to `10.43.37.229`, and the DNSConfig pins the Tailscale nameserver's Service to that same ClusterIP (`nameserver.service.clusterIP` in [`dns-config.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/tailscale/cluster/labk3s/dns-config.yaml)), so a fresh cluster gets the address the forward expects, as long as nothing else takes it first.
