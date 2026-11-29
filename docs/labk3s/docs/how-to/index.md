# How-to guides

- [Get kubectl access](get-kubectl-access.md): the admin kubeconfig or a TKA session, and the `KUBECONFIG` trap inside k8s-deployment.
- [Deploy or change an app](deploy-or-change-an-app.md): through k8s-deployment, because Argo CD reverts live edits.
- [Reach the labk3s Argo CD](reach-the-labk3s-argo-cd.md): the UI at `argo.lab.specht-labs.de` and the API Backstage uses, both behind the lab Gateway.
- [Respond to a labk3s alert](respond-to-a-labk3s-alert.md): one section per labk3s rule and the API availability SLO; Cilium's alerts have their own runbook.
- [Upgrade k3s](upgrade-k3s.md): merge the renovate bump; the servers first, then the workers, one drained node at a time.
- [Drain and reboot a node](drain-and-reboot-a-node.md): by hand, or let a Buckle rollout do it.
- [Check the pod network](check-the-pod-network.md): Cilium's agents, node health, Hubble, and the failures seen so far.
- [Check or roll back the node kernel](check-or-roll-back-the-kernel.md): which kernel a node boots, booting the stock one once with `tryboot`, pinning an older 48-bit release.
- [Take a node out of service](take-a-node-out-of-service.md): taint a dead node, cordon a suspect one, bring it back.
- [Restart pods after the nodes change address](restart-pods-after-the-nodes-change-address.md): the ceph-csi node plugin keeps listening on the old IP.
- [Expose an app on the tailnet](expose-an-app-on-the-tailnet.md): a route on the lab Gateway under `*.lab.specht-labs.de`, the catalog relations for Cilium and the tailnet policy, and when an app still needs a Tailscale Service of its own.
- [Add a worker](add-a-worker.md): a new `clusterpi-worker*` Pi.
- [Add a server](add-a-server.md): another etcd member, tags and grant first, one at a time.
- [Replace or re-create a server](replace-or-re-create-the-server.md): one of three servers, the `k3s-init` rule, and what a fresh datastore breaks.
- [Restore etcd from a snapshot](restore-etcd.md): quorum lost or data bad; `--cluster-reset` with or without a snapshot.
- [Reset k3s](reset-k3s.md): by hand, deliberately not a Buckle removal hook.
