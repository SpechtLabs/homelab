# Respond to a labk3s alert

Use this when Grafana pages or notifies about labk3s. Each rule's `runbook_url` points at its section here. The full list is in [Alerts and dashboards](../reference/alerts-and-dashboards.md).

**Before you start:** [kubectl access](get-kubectl-access.md), and SSH to the nodes (`ssh pi@clusterpi-leader`, or any server or worker; the login shell is fish, so wrap commands in `bash -c '...'`). Grafana is <https://spechtlabs.grafana.net>; the cluster's own rules are in *Infrastructure > Kubernetes Platform*, group `labk3s-platform`. Run kubectl from outside the k8s-deployment checkout ([why](get-kubectl-access.md#the-kubeconfig-trap)):

```sh
export KUBECONFIG=~/.kube/configs/labk3s
```

## labk3s — telemetry missing {#labk3s-telemetry-missing}

Critical. No kubelet scrape from labk3s reached the homelab Mimir tenant for 10 minutes, so every other labk3s rule and the Ceph CSI rules are blind. It fires on NoData and on query errors on purpose.

1. Is the cluster up? `kubectl --context labk3s get nodes`. If the API doesn't answer either, go to *Homelab — labk3s API availability* below.
2. Is Alloy running?

   ```sh
   kubectl --context labk3s -n monitoring get pods
   ```

   `grafana-k8s-monitoring-alloy-metrics-0` and the other Alloy pods should be `Running`.
3. Can it reach the LGTM front door? Alloy posts to `http://lgtm.sphinx-map.ts.net`, which in-cluster DNS resolves to the egress proxy `ts-lab-lgtm-egress-*` (namespace `tailscale`, device `monitoring-lab-lgtm-egress`, `tag:o11y-agent`). Check that pod runs, then the Alloy logs for push errors:

   ```sh
   kubectl --context labk3s -n tailscale get pods -l tailscale.com/parent-resource=lab-lgtm-egress
   kubectl --context labk3s -n monitoring logs grafana-k8s-monitoring-alloy-metrics-0 --tail=50
   ```

4. If the homelab's other telemetry (the Buckle hosts' Alloy) is missing too, the problem is on the specht-labs side (`svc:lgtm`, Mimir), not here.

## labk3s — node NotReady {#node-notready}

A node's kubelet hasn't reported Ready for 10 minutes. A drained reboot normally takes a few minutes, so this one didn't come back. Nodes tainted `node.kubernetes.io/out-of-service` don't count: if the node is dead and stays dead, [take it out of service](take-a-node-out-of-service.md).

1. `kubectl --context labk3s get nodes -o wide`, then on the node:

   ```sh
   ssh pi@clusterpi-worker2 "bash -c 'systemctl status k3s-agent --no-pager; ip -4 addr show tailscale0; journalctl -u k3s-agent -n 50 --no-pager'"
   ```

   (`k3s` instead of `k3s-agent` on the servers `clusterpi-leader`, `blade-pi1` and `blade-pi2`.) No `100.x` address on `tailscale0` means tailscaled is the problem; k3s waits for it.
2. The host's page in Buckle shows whether a rollout is holding it (drained, failed check).
3. `Ready=False` with `cni plugin not initialized`: the node's Cilium agent. [Check the pod network](check-the-pod-network.md).
4. Reboot it if it's hung: [Drain and reboot a node](drain-and-reboot-a-node.md).

## labk3s — pod restarting repeatedly {#pod-restarting-repeatedly}

A container restarted more than 3 times in 6 hours. The summary carries the last termination reason.

- **OOMKilled:** raise the memory limit in the app's overlay in k8s-deployment ([Deploy or change an app](deploy-or-change-an-app.md)).
- **Error** or anything else: read the previous container's log, as the alert's description says:

  ```sh
  kubectl --context labk3s -n <namespace> logs <pod> -c <container> --previous
  ```

The leftovers nothing deploys were deleted on 2026-11-27 ([Who owns what](../reference/ownership.md#leftovers-removed)); a restart loop now is in something Argo CD or Buckle deploys.

## labk3s — pod not ready {#pod-not-ready}

A pod has been Pending, or Running but not Ready, for 15 minutes.

```sh
kubectl --context labk3s -n <namespace> describe pod <pod>
```

The events at the bottom say why: `FailedScheduling` (no node fits, often a node still cordoned after a failed rollout: `kubectl --context labk3s uncordon <node>`), `FailedAttachVolume`/`FailedMount` (ceph-csi, see the Ceph CSI sections), an image pull error, or a failing readiness probe.

## labk3s — volume almost full {#volume-almost-full}

A PVC that isn't on `ceph-rbd` has under 10 % free. Those are `local-path` volumes: a directory on the node's root filesystem, so the number is the **node's disk**. On 2026-11-27 the only reporting one, TKA's `tka-tsnet-state` on `clusterpi-worker1`, showed 22 % free.

1. Find the node and what fills it:

   ```sh
   kubectl --context labk3s -n <namespace> get pod -o wide   # the pod using the PVC
   ssh pi@<node> "bash -c 'df -h /; sudo du -xh --max-depth=2 /var/lib/rancher/k3s 2>/dev/null | sort -h | tail'"
   ```

   Container images under `/var/lib/rancher/k3s/agent/containerd` are the usual weight.
2. Free space there, or move the data to a `ceph-rbd` volume, which can grow.

`ceph-rbd` volumes have their own rule, *Ceph CSI — PVC over 85% full*.

## labk3s — Argo CD app unhealthy {#argo-cd-app-unhealthy}

An Application has been Degraded, Missing or Unknown for 30 minutes.

1. Open it at <https://lab-argocd.sphinx-map.ts.net> ([Reach the labk3s Argo CD](reach-the-labk3s-argo-cd.md)); the resource tree marks the unhealthy resource.
2. Or from the shell: `kubectl --context labk3s -n argocd get application <name> -o yaml` and look at `.status.resources` for the one that isn't `Healthy`.
3. Fix it in git; a live edit gets reverted.

## labk3s — Argo CD app out of sync {#argo-cd-app-out-of-sync}

An Application has been OutOfSync for an hour. Every labk3s app auto-syncs with self-heal, so either its syncs keep failing or Argo CD won't retry: it syncs a revision once and says "already attempted sync" until the next commit.

1. In the UI, the app's *Sync status* and *Last sync* say which resource differs and why the sync failed.
2. A sync that fails on a missing CRD: `SkipDryRunOnMissingResource=true`. A field a controller keeps rewriting: `ignoreDifferences` (see [Deploy or change an app](deploy-or-change-an-app.md#if-it-didnt)).
3. Once fixed in git, the next commit triggers a new attempt. Without a commit, **Sync** in the UI retries.

`1-meta-labk3s` flips to OutOfSync for a few seconds every couple of minutes: its child Application `grafana-k8s-monitoring` looks changed, self-heal re-applies it (a no-op), and it's Synced again. The cause wasn't found (2026-11-27); the hour keeps it quiet, but if it ever sticks, that's where to look.

## labk3s — etcd has no leader {#etcd-has-no-leader}

Critical. A member of labk3s's etcd has seen no raft leader for a minute. Fewer than two of the three servers (`clusterpi-leader`, `blade-pi1`, `blade-pi2`) reach each other on tcp 2380, etcd has no quorum, and the API refuses every write. Running pods keep running.

1. Which servers are up? On each of the three:

    ```sh
    ssh pi@clusterpi-leader "bash -c 'systemctl status k3s --no-pager; sudo k3s kubectl get --raw /readyz/etcd'"
    ```

    A server whose k3s runs but prints no `ok` is up and can't find a leader. A server that doesn't answer at all is down: see its host page in Buckle, and the [fleet docs](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/) for a host that's offline.
2. If two or three run k3s and still have no leader, it's the path between them. From one server, `tailscale ping blade-pi1` (and the other); then `journalctl -u k3s -n 200 --no-pager` for etcd's messages about its peers. The grant `tag:k3s-server` to `tag:k3s-server` on tcp 2379 and 2380 must be in the policy ([Addresses, ports and Services](../reference/network.md#between-the-servers)), and each server must still carry `tag:k3s-server`.
3. Grafana's Explore on `mimir-homelab` shows each member's view: `etcd_server_has_leader{job="etcd"}` by `instance`.
4. If two servers are gone and won't come back soon, reset etcd to the survivor: [Restore etcd from a snapshot](restore-etcd.md#lost-quorum-reset-to-the-survivor).

## labk3s — etcd member missing {#etcd-member-missing}

Fewer than three members have reported metrics with a leader for 10 minutes. etcd keeps quorum with two, but one more failure stops the API. A drained server reboot takes a few minutes, so this one didn't come back. The rule alerts on no data too, so it also fires when no server's etcd metrics arrive at all.

1. Find the missing member in Grafana's Explore (`mimir-homelab`):

    ```promql
    max by (instance) (etcd_server_has_leader{job="etcd"})
    ```

    Each server reports as `<host>:2381`. The missing one is absent or at 0.
2. On that server: `kubectl --context labk3s get nodes`, then

    ```sh
    ssh pi@blade-pi2 "bash -c 'systemctl status k3s --no-pager; sudo k3s kubectl get --raw /readyz/etcd; journalctl -u k3s -n 100 --no-pager'"
    ```

    Its host page in Buckle shows whether a rollout holds it (drained, failed check).
3. k3s runs and `/readyz/etcd` prints `ok`, but the metrics are missing: the scrape. Each server's own Alloy reads `127.0.0.1:2381` (`systemctl status alloy` there). If no server reports, check the homelab's other telemetry first, as under *labk3s — telemetry missing*.
4. The server is dead: [Replace or re-create a server](replace-or-re-create-the-server.md). Until it's back, don't reboot or change either of the other two.

## labk3s — etcd leader keeps changing {#etcd-leader-keeps-changing}

More than three leader elections in an hour. Each one stalls writes for seconds. A member that misses heartbeats (every 500 ms; election timeout 5 s) starts one, so the cause is usually a slow disk or a slow tailnet path between the servers.

1. A server restart costs an election when its member was the leader. If the elections line up with a rollout or the nightly reboots (03:00 and 05:30 Europe/Berlin), that's the explanation.
2. Otherwise check the disks: *labk3s — etcd disk slow* below, or `etcd_disk_wal_fsync_duration_seconds` per `instance` in Explore.
3. Check the path: from each server, `tailscale ping` the other two. Replies through DERP instead of a direct path add latency.
4. `journalctl -u k3s -n 200 --no-pager` on the servers for etcd's warnings about slow requests or heartbeats.

## labk3s — etcd disk slow {#etcd-disk-slow}

The 99th percentile of one member's WAL fsync has been over 100 ms for 10 minutes. NVMe does it in about 1.5 ms. etcd waits for that fsync on every write, so slow fsyncs cost heartbeats and then leaders.

1. On the server named in the alert's `instance`:

    ```sh
    ssh pi@blade-pi1 "bash -c 'sudo dmesg | grep -i nvme | tail -20; df -h /'"
    ```

    I/O errors or resets in the kernel log point at the drive. No module installs smartmontools, so SMART data needs it installed by hand first.
2. Look for what else writes to the disk: image pulls, a pod with heavy `local-path` I/O, a full root filesystem.
3. A failing drive means a new server: [Replace or re-create a server](replace-or-re-create-the-server.md).

## labk3s — etcd database near its quota {#etcd-database-near-its-quota}

A member's database has used more than 80 % of its 2 GiB quota for 30 minutes. Past the quota etcd raises a `NOSPACE` alarm and refuses every write. k3s compacts old revisions every 5 minutes, but compaction only frees space inside the file; a defragmentation returns it. The nightly snapshot was 13.5 MB on 2026-11-29, so a database near 1.6 GB means something writes far more than it did.

1. Find what grew. In Explore, `etcd_mvcc_db_total_size_in_bytes{job="etcd"}` over the last days shows when; the API's object counts show what:

    ```sh
    kubectl --context labk3s get --raw /metrics | grep '^apiserver_storage_objects' | sort -k2 -n | tail
    ```

2. Stop the writer (a controller in a loop, a flood of Events) in git, as for any app.
3. Take a snapshot, then defragment one member at a time (below):

    ```sh
    ssh pi@clusterpi-leader "bash -c 'sudo k3s etcd-snapshot save --name before-defrag'"
    ```

!!! warning "Unverified: defragmenting"
    k3s has no defrag command, and no etcdctl is installed on the servers. With an `etcdctl` of etcd 3.7 (from the etcd release or image), on each server in turn:

    ```sh
    sudo etcdctl --endpoints=https://127.0.0.1:2379 \
      --cacert=/var/lib/rancher/k3s/server/tls/etcd/server-ca.crt \
      --cert=/var/lib/rancher/k3s/server/tls/etcd/client.crt \
      --key=/var/lib/rancher/k3s/server/tls/etcd/client.key \
      defrag
    ```

    A member blocks while it defragments. If the `NOSPACE` alarm was raised, `etcdctl ... alarm disarm` clears it afterwards. Not run on labk3s.

## labk3s — etcd proposals failing {#etcd-proposals-failing}

More than five proposals (writes) failed within 15 minutes. That happens around a leader election or with quorum gone.

1. Read it with the other etcd alerts. With *etcd has no leader* or *etcd member missing* firing, follow those sections.
2. Alone and short-lived: an election. *labk3s — etcd leader keeps changing* and `etcd_server_leader_changes_seen_total` in Explore say whether elections happened at the same time.
3. If proposals keep failing with a stable leader, `journalctl -u k3s -n 200 --no-pager` on the leader (`etcd_server_is_leader{job="etcd"}` is 1 for it).

## Homelab — labk3s API availability {#labk3s-api-availability}

Fires as *Error Budget Burn Rate is Very High* (critical) or *High* (warning).

The probe runs on isa (the o11y collector) every 30 s against `https://labk3s.sphinx-map.ts.net:6443/readyz` and counts a `401` as up. So the alert means the API didn't answer through `svc:labk3s`, which can be the Service, the servers, or isa's view of either. With three servers behind the Service, one server down shouldn't cost availability: a server drains itself from `svc:labk3s` when its k3s stops. Probes failing means no server answered, or a server that answers badly is still advertised.

1. Try the same path yourself:

   ```sh
   dig +short labk3s.sphinx-map.ts.net
   curl -sk -o /dev/null -w '%{http_code}\n' https://labk3s.sphinx-map.ts.net:6443/readyz
   ```

   You should see `100.67.145.122` and `401`. A different address means the Service changed; see step 4.
2. Ask the API with credentials:

   ```sh
   KUBECONFIG=~/.kube/configs/labk3s kubectl --context labk3s get --raw /readyz
   ```

   `ok` here while isa's probe fails points at isa or its grant, not at labk3s.
3. If it fails for you too, look at the servers, one at a time (`clusterpi-leader`, `blade-pi1`, `blade-pi2`):

   ```sh
   ssh pi@clusterpi-leader "bash -c 'systemctl status k3s --no-pager; sudo k3s kubectl get --raw /readyz/etcd; journalctl -u k3s -n 100 --no-pager'"
   ```

   The unit restarts by itself (`Restart=always`), and its start waits up to 2 minutes for `tailscale0` to get its IPv4. A k3s that never comes up after a reboot often means tailscaled didn't. If `/readyz/etcd` fails on two or three servers, etcd has no quorum: *labk3s — etcd has no leader* above.
4. Open the servers in the Buckle UI (<https://buckle.sphinx-map.ts.net>). The `k3s-server` checks say which layer broke: `apiserver` (local `/readyz`), `etcd` (local `/readyz/etcd`), `svc-api` (the same through the Service, checking the certificate name), `svc-ip` (MagicDNS still returns `k3s_service_ip`) and `svc-advertised` (this server is one of the Service's hosts). If `svc-ip` fails, the Service's VIP no longer matches [`k3s_service_ip`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-server/module.yaml) and the cluster advertises a dead address: update the var to the new VIP and let the rollout restart k3s.
5. Check which servers serve the Service: on each, `tailscale debug prefs | grep -A3 AdvertiseServices` lists `svc:labk3s` while it's advertised. A server with a working API that isn't listed never ran `k3s-svc advertise` successfully (it gives up after 5 minutes of no `/readyz`); `sudo systemctl restart k3s` there runs it again, as long as the other two servers are healthy. A server listed while its API is broken should be drained by hand: `sudo tailscale serve drain svc:labk3s`. The `svc-k3s` task in `modules/k3s-server` (re)writes the serve config (`--tcp=6443 tcp://localhost:6443`) whenever it's missing, and the host needs `tag:k3s-server` to be auto-approved for the Service.

## Ceph CSI — node plugin missing {#ceph-csi-node-plugin-missing}

The Ceph docs carry the runbook the alert links to; this is the labk3s side.

A node has no live `csi-rbdplugin` reporting metrics, so pods with `ceph-rbd` volumes can't mount there.

1. List the node plugin pods:

   ```sh
   KUBECONFIG=~/.kube/configs/labk3s kubectl --context labk3s -n ceph-csi-rbd get pods -l component=nodeplugin -o wide
   ```

   One pod per node that isn't out of service (eight on 2026-11-29), `3/3 Running`, with the node's `100.x` address as pod IP.
2. If all of them run but the alert holds, the plugin is probably listening on an old address. That happened on 2026-11-26 after the nodes moved to the tailnet; follow [Restart pods after the nodes change address](restart-pods-after-the-nodes-change-address.md).
3. If a pod is missing or crashing, `kubectl describe` and its logs come next. The Ceph side (mons reachable, `client.k3s` key) is in the [Ceph docs](https://backstage.k8s.specht-labs.de/docs/default/system/ceph/).

## The other Ceph CSI rules {#ceph-csi-other}

For *no provisioner*, *volume operations failing* and *PVC over 85% full* the alerts link the [Ceph runbooks](https://backstage.k8s.specht-labs.de/docs/default/system/ceph/). From labk3s:

- **No provisioner:** `kubectl --context labk3s -n ceph-csi-rbd get pods -l component=provisioner`. Two replicas; new PVCs stay `Pending` while none is live.
- **Operations failing:** the *Ceph CSI (RBD)* dashboard (Infrastructure > Ceph) shows which gRPC method fails; the provisioner's logs say why.
- **PVC over 85%:** `ceph-rbd` volumes expand. Raise the PVC's request in k8s-deployment ([Deploy or change an app](deploy-or-change-an-app.md)), not with `kubectl edit`.

## Check it worked

The rule goes back to Normal in Grafana. For the SLO, the burn-rate alert clears once the short window recovers; the error budget itself stays spent.

## If it didn't

Start from the node: `kubectl --context labk3s get nodes`, then the node's k3s unit as under *labk3s — node NotReady* above. For the etcd rules, start from the three servers' `/readyz/etcd`.
