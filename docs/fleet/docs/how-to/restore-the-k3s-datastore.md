# Restore the k3s datastore

Use this when labk3s has to go back to the `k3s` backup: etcd lost its data or its quorum, or a bad
change has to be undone for the whole cluster. labk3s's datastore is k3s's embedded etcd since
2026-11-29, one member in each of the three k3s servers (clusterpi-leader, blade-pi1, blade-pi2).
The `k3s` backup is a nightly `k3s etcd-snapshot save` on the `k3s-init` server, clusterpi-leader
([Backups](../reference/backups.md)).

This page covers the Buckle side: which copy to take, and keeping Buckle out of the way. The
restore itself (`k3s server --cluster-reset`, the other servers rejoining) is in the labk3s docs:
[Restore etcd from a snapshot](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/how-to/restore-etcd/).
One lost server needs no restore: two of three members keep quorum, and the server joins again
fresh ([Add a server](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/how-to/add-a-server/)).

What comes back: every Kubernetes object as of the snapshot, and the cluster's bootstrap data (CA
and service-account keys), which k3s keeps in the datastore encrypted with its token. The token
is `K3S_TOKEN` in Buckle's secrets, written into `/etc/rancher/k3s/config.yaml` by
`modules/k3s-server`, so a restored snapshot opens with the config Buckle already wrote.

!!! danger "Root-only"
    A snapshot holds the cluster's CA keys and every Secret in the cluster.

!!! warning "Unverified"
    Nobody has restored labk3s from an etcd snapshot yet. The nightly snapshot itself was tested on
    2026-11-29 (`k3s-nightly-clusterpi-leader-1795964957`, 13.5 MB); the restore steps are k3s's
    documented procedure.

**Before you start:** SSH to the three servers as `pi`; the Buckle API or UI. Decide what you lose:
everything created after the snapshot's time (Argo CD puts git's state back; volumes ceph-csi
provisioned since then lose their PersistentVolume objects while their RBD images stay in Ceph).
The workers keep their pods running while the servers are down.

1. Pause the three servers in Buckle so drift correction doesn't start `k3s` again mid-restore
   ([Pause a host for manual work](pause-a-host-for-manual-work.md)):

    ```sh
    bpost hosts/clusterpi-leader/pause '{}'
    bpost hosts/blade-pi1/pause '{}'
    bpost hosts/blade-pi2/pause '{}'
    ```

2. Pick the snapshot. On clusterpi-leader:

    ```sh
    ssh pi@clusterpi-leader "bash -c 'sudo ls -lt /var/backups/k3s/ /var/lib/rancher/k3s/server/db/snapshots/'"
    ```

    `/var/backups/k3s/` holds the last three nightly copies; the NAS folder `k3s` holds 14 days
    (mount it as in [Restore the Buckle secrets](restore-the-buckle-secrets.md), step 1, folder
    `k3s`). k3s's own snapshots, 00:00 and 12:00, five kept, are in
    `/var/lib/rancher/k3s/server/db/snapshots/` on every server.
3. Check that it's an etcd snapshot. Copies from before 2026-11-29 carry the same name,
    `k3s-nightly-<date>.db`, but are SQLite databases from the old datastore, and so is
    `/var/backups/k3s/pre-etcd-2026-11-29.db`:

    ```sh
    ssh pi@clusterpi-leader "bash -c 'sudo head -c 15 /var/backups/k3s/k3s-nightly-<date>.db; echo'"
    ```

    `SQLite format 3` means the old datastore: the labk3s restore doesn't take it.
4. Restore as in
   [Restore etcd from a snapshot](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/how-to/restore-etcd/),
   section *Full restore from a snapshot*, with the path from step 2.
5. Resume the three servers:

    ```sh
    bpost hosts/clusterpi-leader/resume '{}'
    bpost hosts/blade-pi1/resume '{}'
    bpost hosts/blade-pi2/resume '{}'
    ```

## Check it worked

```sh
KUBECONFIG=~/.kube/configs/labk3s kubectl --context labk3s get nodes
ssh pi@clusterpi-leader "bash -c 'sudo buckle health | grep k3s-server'"
```

Every node that was `Ready` before is `Ready` again; `k3s-server/unit`, `kubelet`, `apiserver` and
`etcd` pass on each of the three servers. Argo CD on labk3s syncs its apps back to git within
minutes. The next night's backup runs as before (`nas-backup.timer`, 02:00).

## If it didn't

- k3s logs that it can't decrypt the bootstrap data: the token differs from the one the snapshot
  was made with. Restore `K3S_TOKEN` from the same night's `buckle-secrets`
  ([Restore the Buckle secrets](restore-the-buckle-secrets.md)) and let Buckle rewrite
  `config.yaml`.
- Never give a second server `cluster-init` (the `k3s-init` group): a server that starts with it
  and no etcd data of its own founds a new, empty cluster.
- Workloads and the cluster itself belong to the
  [labk3s docs](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/).
