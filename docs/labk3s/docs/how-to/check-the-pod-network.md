# Check the pod network

Use this when pods can't reach each other, a node is `NotReady` with `cni plugin not initialized`, or a Cilium agent won't start. The pod network is Cilium, as the CNI only ([Cilium as the CNI](../explanation/cilium.md)).

**Before you start:** [kubectl access](get-kubectl-access.md). The agent on a node is the `cilium` pod in `kube-system` there; its CLI is `cilium-dbg` inside the `cilium-agent` container.

```sh
export KUBECONFIG=~/.kube/configs/labk3s
cilium_on() { kubectl --context labk3s -n kube-system get pods -l k8s-app=cilium --field-selector spec.nodeName="$1" -o name; }
```

## 1. Are the agents up?

```sh
kubectl --context labk3s -n kube-system get pods -l 'k8s-app=cilium' -o wide
kubectl --context labk3s -n kube-system get pods -l io.cilium/app=operator -o wide
kubectl --context labk3s get nodes
```

One agent per node that isn't out of service, all `1/1 Running`, and one operator. A node is `Ready` only once its agent has written the CNI config.

## 2. What does the agent say?

```sh
kubectl --context labk3s -n kube-system exec "$(cilium_on clusterpi-worker1)" -c cilium-agent -- cilium-dbg status
```

Healthy looks like: `Kubernetes: Ok`, `KubeProxyReplacement: False`, `Routing: Network: Tunnel [vxlan]`, `Masquerading: IPTables`, `IPAM` allocating from the node's own `10.42.x.0/24`, and `Cluster health: N/N reachable`, one per node with a Cilium agent. That's every node not tainted out of service, the cordoned `clusterpi-worker2` included: 8 of the 9 nodes on 2026-11-29.

## 3. Can the nodes reach each other?

```sh
kubectl --context labk3s -n kube-system exec "$(cilium_on clusterpi-leader)" -c cilium-agent -- cilium-health status
```

Each node has two columns. **Node** is the agent's probe of the other node's tailnet address (tcp 4240 and ICMP). **Endpoints** is a probe through VXLAN to that node's health endpoint, a pod address. Endpoints `1/1` means pod traffic works between those nodes; Node `0/1` alone points at the tailnet grant for tcp 4240 (`api:labk3s-node-mesh`, [Addresses, ports and Services](../reference/network.md)). Probes run every two minutes, so check the timestamp after a change.

## 4. Watch the traffic

Hubble runs inside each agent, without relay or UI:

```sh
kubectl --context labk3s -n kube-system exec "$(cilium_on clusterpi-worker1)" -c cilium-agent -- hubble observe --last 50
kubectl --context labk3s -n kube-system exec "$(cilium_on clusterpi-worker1)" -c cilium-agent -- hubble observe --verdict DROPPED --last 50
```

It sees only flows through that node. A `DROPPED` with `Policy denied` is a NetworkPolicy at work.

## What went wrong before

All of these came up during the switch from flannel on 2026-11-28/29 ([History](../explanation/history.md#flannel-to-cilium)).

| You see | Cause | Fix |
|---|---|---|
| node `NotReady`, `cni plugin not initialized`, but the agent runs | the CNI config is somewhere containerd doesn't look. With flannel off, k3s's containerd reads `/etc/cni/net.d`; look for `05-cilium.conflist` there | the chart's default `cni` paths (`apps/cilium/cluster/labk3s/helm-values.yaml`) |
| agent log: `creating vxlan device cilium_vxlan: ... address already in use` | `flannel.1` still holds udp 8472 | reboot the node; k3s with `flannel-backend: none` doesn't create it again |
| init container `config` exits 255, `dial tcp 10.43.0.1:443: i/o timeout` | host-network traffic to the ClusterIP left `tailscale0` with the node's LAN address | `k8sServiceHost: labk3s.sphinx-map.ts.net`; already set |
| a container exits 139 with no output, on one node only | the image's unpacked files are corrupt on that node's disk. Compare `sha256sum` of the binary under `/var/lib/rancher/k3s/agent/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/*/fs/` with another node's | remove the image there (`sudo k3s crictl rmi <id>`), delete the pod so it pulls again, and consider [taking the node out of service](take-a-node-out-of-service.md) |

## If it's not Cilium

`tailscale ping` between the two nodes' tailnet names tests the path under the VXLAN. A node whose `tailscale0` has no `100.x` address can't start k3s at all ([k3s over the tailnet](../explanation/k3s-over-the-tailnet.md)).
