# Reset k3s

Use this when you want to wipe k3s off the labk3s nodes and start over with an empty cluster. This destroys the cluster: every object, secret, PV binding and the CA. To get the old cluster back instead, use [Restore etcd from a snapshot](restore-etcd.md).

**Before you start:** root on the nodes (admins may Tailscale-SSH as root to `tag:k3s-node`). Read [Replace or re-create the server](replace-or-re-create-the-server.md) for what breaks afterwards.

Reset is by hand on purpose. A Buckle task with a removal hook (say `k3s-uninstall.sh`) runs whenever its rendered command changes, so a harmless refactor of the module could wipe the cluster. `homelab-ansible` had a `k3s-reset.yml`; it wasn't ported.

The uninstall scripts from k3s's installer are on the clusterpi nodes: `/usr/local/bin/k3s-uninstall.sh` on `clusterpi-leader`, `/usr/local/bin/k3s-agent-uninstall.sh` on the workers (both checked 2026-11-26). The blades got k3s from Buckle, not from the old installer, so they may not have them. They stop k3s, remove its binary, unit and `/etc/rancher/k3s`, and delete `/var/lib/rancher/k3s`. The old `k3s-reset.yml` ran exactly these.

!!! warning "Unverified"
    Not run since the move to Buckle. As long as the hosts stay in the `k3s-server`/`k3s-agent` groups, Buckle puts k3s back: drift correction re-applies a host's modules (the repo's notes put that at about 15 minutes), which reinstalls the binary, config and unit and starts a fresh cluster. Whether that's what you want, or whether you should take the hosts out of the groups first, depends on why you're resetting.

1. Agents first, one at a time:

   ```sh
   ssh root@clusterpi-worker1 /usr/local/bin/k3s-agent-uninstall.sh
   ```

   Repeat for `clusterpi-worker2` to `clusterpi-worker4`, `blade-pi3` and `blade-pi4`.
2. Then the servers, `blade-pi1` and `blade-pi2` first and the `k3s-init` server (`clusterpi-leader`) last:

   ```sh
   ssh root@clusterpi-leader /usr/local/bin/k3s-uninstall.sh
   ```

   On a node without the script, stop k3s and delete `/var/lib/rancher/k3s` and `/etc/rancher/k3s` by hand.

3. Remove the seed's checkout of k8s-deployment on the `k3s-init` server. `argocd-seed` clones it once and never updates it, and the uninstall script leaves it, so the seed would render the k8s-deployment of the cluster's first install:

   ```sh
   ssh root@clusterpi-leader rm -rf /var/lib/argocd-seed/k8s-deployment
   ```

4. Let Buckle bring k3s back, or start a rollout. The `k3s-init` server starts a new etcd (`cluster-init: true`), and the other two servers join it through `svc:labk3s` once it answers. On the empty API, `argocd-seed` clones `main`, installs Cilium (the nodes stay `NotReady` until it runs) and Argo CD, and `workloads/argocd-root` creates `1-meta-labk3s`.

## Check it worked

`kubectl --context labk3s get nodes` (with a [fresh admin kubeconfig](get-kubectl-access.md)) shows the nodes with a young `AGE`, and `kubectl --context labk3s -n argocd get applications` fills up as Argo CD syncs.

## If it didn't

The `k3s-server` and `k3s-agent` checks in Buckle say which host is stuck. Then go through the list in [Replace or re-create the server](replace-or-re-create-the-server.md#steps): the workers, TKA's CA, Backstage's token.
