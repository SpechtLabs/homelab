# Add a server

Use this when another machine should join labk3s's control plane as a k3s server and etcd member. `blade-pi1` and `blade-pi2` joined this way on 2026-11-29. Keep the count odd: from three, the next useful step is five, added one at a time ([Why three](../explanation/control-plane.md#why-three-not-two-or-four)).

**Before you start:** the machine runs Raspberry Pi OS and is on the tailnet. The three servers are healthy (`ok` from `sudo k3s kubectl get --raw /readyz/etcd` on each). The grant `tag:k3s-server` to `tag:k3s-server` on tcp 2379 and 2380 (API `labk3s-etcd`) is live in the tailnet policy: without it the new server can't reach the other members and never joins etcd. It has been since 2026-11-29; for a new grant, merge Backstage's policy pull request first.

1. **Tag the device** in the Tailscale admin console (Machines > the device > Edit ACL tags):

    | Tag | Why |
    |---|---|
    | `tag:buckle-agent` | the Buckle server accepts only agents carrying it |
    | `tag:k3s-node` | the node mesh (VXLAN, kubelet, Cilium health) and `svc:labk3s` tcp:6443, which it joins through |
    | `tag:k3s-server` | etcd on tcp 2379 and 2380 to the other servers, and the autoApprover that makes it a host of `svc:labk3s` |
    | `tag:ceph-client` | ceph-csi's node plugin runs on every node and needs the Ceph mons and OSDs |

    A blade keeps `tag:compute-blade` as well. Nothing in this repo sets tags (`modules/tailscale` never touches them), so the console is the only place they come from. Set them before the first rollout reaches the host.
2. **Enrol it in Buckle** ([fleet docs](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/)), add `fixtures/facts/<host>.json` for CI, and add it to the catalog: its `Resource` in [`catalog/hardware.yaml`](https://github.com/SpechtLabs/homelab/blob/main/catalog/hardware.yaml), `dependsOn` in [`modules/k3s-server/catalog-info.yaml`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-server/catalog-info.yaml), and `appliesTo` of `tag-k3s-node`, `tag-k3s-server` and `tag-ceph-client` in [`tailscale/policy/tags.yaml`](https://github.com/SpechtLabs/homelab/blob/main/tailscale/policy/tags.yaml).
3. **Add it to `k3s-server`** in [`buckle.yaml`](https://github.com/SpechtLabs/homelab/blob/main/buckle.yaml), never to `k3s-init`:

    ```yaml
    k3s-server: 'host.id in ["clusterpi-leader", "blade-pi1", "blade-pi2", "<host>"]'
    ```

    Push it. The rollout writes a config with `server: https://labk3s.sphinx-map.ts.net:6443`, k3s joins through `svc:labk3s` and adds itself as an etcd member, and `k3s-svc advertise` puts it into the Service once its `/readyz` says `ok`. `k3s-server: parallel: 1` keeps it to one server at a time.
4. **Wait** until its `etcd` check passes before you add the next one.
5. **Look for stale watches.** A new member's promotion can cost the cluster its leader for a few seconds (it did on 2026-11-29, at two members), and clients connected at that moment may keep watches that never catch up. Check that every Cilium agent knows every node and that no DaemonSet counts fewer ready pods than are running:

    ```sh
    kubectl --context labk3s get ds -A --no-headers | awk '$3!=$5 || $3!=$7'
    kubectl --context labk3s get pods -A --no-headers | awk '$4=="Terminating"'
    ```

    Both should print nothing, and `cilium-dbg node list` in each agent should list every node ([Check the pod network](check-the-pod-network.md)). Fix a stale node by restarting its Cilium agent (`kubectl delete pod`) or `k3s-agent` on it (pods keep running).

With more than three servers, raise the threshold of *labk3s — etcd member missing* (`lt 3` in `grafanaalertrules-labk3s.yaml` in k8s-deployment) to the new count.

## Check it worked

```sh
export KUBECONFIG=~/.kube/configs/labk3s
kubectl --context labk3s get nodes -o wide
ssh pi@<host> "bash -c 'sudo k3s kubectl get --raw /readyz/etcd; tailscale debug prefs | grep -A3 AdvertiseServices'"
```

The node is `Ready` with the `control-plane` and `etcd` roles, `/readyz/etcd` prints `ok`, and `AdvertiseServices` lists `svc:labk3s`. In Buckle its `k3s-server` checks pass, `etcd` and `svc-advertised` included.

## If it didn't

- **k3s keeps restarting:** `journalctl -u k3s -n 100 --no-pager`. A timeout to `labk3s.sphinx-map.ts.net:6443` is a missing `tag:k3s-node`; timeouts to the other servers on 2379 or 2380 are a missing `tag:k3s-server` or a grant that isn't live.
- **`svc-advertised` fails:** the API never got ready within `k3s-svc`'s 5 minutes, or the device lacks `tag:k3s-server` and the Service isn't approved for it.
