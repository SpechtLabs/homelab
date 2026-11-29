# Restore etcd from a snapshot

Use this when labk3s's etcd has lost quorum or its data: the API doesn't answer and *labk3s — etcd has no leader* fires, or a bad change has to be undone for the whole cluster. Pick the case:

| What's gone | Quorum | Do |
|---|---|---|
| One server | kept (2 of 3) | no restore: [Replace or re-create a server](replace-or-re-create-the-server.md) |
| Two servers, one left with its data | lost | [Reset to the survivor](#lost-quorum-reset-to-the-survivor) |
| All three, or the data itself is bad | lost | [Full restore from a snapshot](#full-restore-from-a-snapshot) |

!!! danger "Root-only"
    A snapshot holds the cluster's CA keys and every Secret in the cluster.

!!! warning "Unverified"
    Nobody has restored labk3s's etcd yet. The steps are k3s's documented `--cluster-reset` procedure adapted to Buckle running the unit.

**Before you start:** SSH to the servers as `pi` (fish: run `bash` first); the Buckle API or UI. The workers keep their pods running while the API is down. Know which server is in `k3s-init` (`clusterpi-leader` on 2026-11-29): it has `cluster-init: true` and no `server:`, so it can't join a cluster, only start one ([The control plane](../explanation/control-plane.md#the-k3s-init-server)).

Pause every server you'll work on, so drift correction doesn't start `k3s` again mid-restore ([Pause a host for manual work](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/how-to/pause-a-host-for-manual-work/)):

```sh
bpost hosts/clusterpi-leader/pause '{}'
bpost hosts/blade-pi1/pause '{}'
bpost hosts/blade-pi2/pause '{}'
```

## Where the snapshots are

| Snapshot | Where |
|---|---|
| k3s's own, 00:00 and 12:00 on every server, 5 kept | `/var/lib/rancher/k3s/server/db/snapshots` on each server |
| `k3s-nightly-*`, 02:00 Europe/Berlin on the `k3s-init` server | the same directory there, `/var/backups/k3s/k3s-nightly-<date>.db` (3 days), and the NAS folder `k3s` (14 days) |

List them on a server:

```sh
sudo k3s etcd-snapshot ls
sudo ls -lt /var/lib/rancher/k3s/server/db/snapshots /var/backups/k3s
```

For a copy from the NAS, mount the folder `k3s` as in [Restore the Buckle secrets](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/how-to/restore-the-buckle-secrets/), step 1. Every snapshot opens only with the token it was made with, `K3S_TOKEN`, which Buckle already wrote into `/etc/rancher/k3s/config.yaml`.

## Lost quorum: reset to the survivor

One server is left with its etcd data, two are gone or broken. `--cluster-reset` makes the survivor a one-member cluster with all its data. Nothing is rolled back.

1. If the `k3s-init` server is one of the lost ones, take it out of `k3s-init` (`buckle.yaml`, for example `k3s-init: 'false'`) before it comes back, so it joins instead of founding a new cluster. Set the group again once all three are members.
2. On the survivor, stop k3s and reset the membership:

    ```sh
    sudo systemctl stop k3s
    sudo k3s server --cluster-reset
    ```

    k3s reads its config file, resets etcd to this one member and says when it's done that k3s should be started again without the flag.
3. Start it:

    ```sh
    sudo systemctl start k3s
    sudo k3s kubectl get --raw /readyz/etcd
    ```

    You should see `ok`. The API answers again through `svc:labk3s` once `k3s-svc advertise` has run.
4. On each other server, when it's back: stop k3s, move its old member data aside and start it, so it joins the survivor through `svc:labk3s`. One server at a time:

    ```sh
    sudo systemctl stop k3s
    sudo mv /var/lib/rancher/k3s/server/db/etcd /var/lib/rancher/k3s/server/db/etcd.old-$(date +%Y%m%d%H%M%S)
    sudo systemctl start k3s
    ```

5. Resume the hosts: `bpost hosts/<host>/resume '{}'`.

## Full restore from a snapshot

Every object goes back to the snapshot's time. You lose everything created after it: Argo CD puts git's state back, but volumes ceph-csi provisioned since then lose their PersistentVolume objects while their RBD images stay in Ceph.

1. Stop k3s on all three servers:

    ```sh
    sudo systemctl stop k3s
    ```

2. On the `k3s-init` server, restore. If that server is gone, use another one and take the lost one out of `k3s-init` as in the section above.

    ```sh
    sudo k3s server --cluster-reset --cluster-reset-restore-path=/var/backups/k3s/k3s-nightly-<date>.db
    ```

    A snapshot from k3s's own schedule works the same way, with its path under `/var/lib/rancher/k3s/server/db/snapshots`.
3. Start k3s there and check it:

    ```sh
    sudo systemctl start k3s
    sudo k3s kubectl get --raw /readyz/etcd
    ```

4. On each other server, one at a time, move the old member data aside and start k3s, so it joins the restored cluster:

    ```sh
    sudo mv /var/lib/rancher/k3s/server/db/etcd /var/lib/rancher/k3s/server/db/etcd.old-$(date +%Y%m%d%H%M%S)
    sudo systemctl start k3s
    ```

5. Resume the hosts in Buckle.

## Check it worked

```sh
KUBECONFIG=~/.kube/configs/labk3s kubectl --context labk3s get nodes
ssh pi@blade-pi1 "bash -c 'sudo k3s kubectl get --raw /readyz/etcd; sudo buckle health | grep k3s-server'"
```

All nodes are `Ready` (except those out of service), each server prints `ok` and passes its `k3s-server` checks, and *labk3s — etcd member missing* returns to Normal once three members report with a leader. Argo CD syncs its apps back to git within minutes.

## If it didn't

- **k3s logs that it can't decrypt the bootstrap data:** the token differs from the one the snapshot was made with. Restore `K3S_TOKEN` from the same night's `buckle-secrets` ([Restore the Buckle secrets](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/how-to/restore-the-buckle-secrets/)) and let Buckle rewrite `config.yaml`.
- **A server won't rejoin:** `journalctl -u k3s -n 100 --no-pager` on it. Old member data still in `/var/lib/rancher/k3s/server/db/etcd` is the usual cause.
- **A server came up as its own cluster:** it had `cluster-init` and no data. Stop it, take it out of `k3s-init`, move its etcd data aside and start it again.
- **The SQLite datastore from before 2026-11-29** is still at `/var/backups/k3s/pre-etcd-2026-11-29.db` on `clusterpi-leader`. It isn't an etcd snapshot, and going back to it means going back to SQLite on one server; nothing here covers that.
