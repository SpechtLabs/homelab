# Cilium as the CNI

labk3s runs Cilium as its pod network and network policy engine. k3s's flannel is off (`flannel-backend: none`), k3s's kube-proxy stays, and Cilium has its L7 proxy (`cilium-envoy`) but no Hubble relay and no UI. The Helm values are in k8s-deployment [`apps/cilium/cluster/labk3s/helm-values.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/cilium/cluster/labk3s/helm-values.yaml), and Argo CD's `cilium` Application deploys them.

## The kernel

Cilium needs eBPF and a handful of kernel options. Raspberry Pi OS's own kernels have all of them: BPF and its JIT, cgroup BPF, tcx, netkit, VXLAN, ipset. GENEVE is off, so the tunnel is VXLAN. There is no BTF, which Cilium doesn't need.

Its L7 proxy needed more. Envoy's allocator, tcmalloc, needs a 48-bit virtual address space, and the Pi 4 kernel (`rpi-v8`, which the CM4 blades run too) has 39 bits: Envoy died at start with `MmapAligned() failed` ([cilium/proxy#1027](https://github.com/cilium/proxy/issues/1027)). Until 2026-11-29 Cilium ran with `l7Proxy: false` and no Envoy for that reason. Since then the Pi 4 and CM4 nodes boot a rebuild of the stock kernel with 48-bit addresses ([The 48-bit kernel](kernel-va48.md)); the leader's Pi 5 kernel has 47 bits already.

## The L7 proxy

`l7Proxy: true` and `envoy.enabled: true`: `cilium-envoy` runs as a DaemonSet on every node (its metrics on hostNetwork :9964, scraped over the tailnet). What it brings:

- **DNS-aware policies, in principle.** With the proxy, the network policy can render an `fqdn:` destination (Cloudflare's API, Let's Encrypt, the Helm chart repositories) as a `toFQDNs` rule, with every pod's DNS going through Cilium's DNS proxy. On labk3s that broke DNS for the whole cluster on 2026-11-29 (below), so its policy still renders `fqdn:` destinations as `entity:world` on their ports (`l7Proxy: false` in the policy definition, which is separate from the Helm value).
- **HTTP-aware policies**, should a rule need one.
- **Hubble's HTTP metrics** for traffic the proxy sees.

Envoy Gateway's Envoy (the [lab Gateway](lab-gateway.md)) is a separate deployment and needs the 48-bit kernel too.

## What stayed the same

- **Pod CIDRs.** `ipam.mode: kubernetes`: k3s still hands each node its `/24` out of `10.42.0.0/16`, and Cilium uses it, so pod addresses look as they did under flannel.
- **The tunnel.** VXLAN on udp 8472 between the nodes' tailnet addresses, the port the `tag:k3s-node` grant already had. `tailscale0`'s MTU is 1280; `MTU: 1280` tells Cilium so, and it subtracts the 50 bytes of VXLAN, so pods run at 1230 as before.
- **Services.** k3s's kube-proxy still programs ClusterIPs with iptables. No kube-proxy replacement means no socket load balancing to work around for the Tailscale operator's proxies.
- **Masquerading.** Pod traffic to the tailnet (the Ceph mons, tsidp, `svc:lgtm`) leaves through the node and is masqueraded to the node's tailnet address by an iptables rule, as with flannel.

## Two things that aren't the chart's defaults for k3s

**The CNI paths are the defaults.** While flannel runs, k3s points its containerd at its own CNI paths (`/var/lib/rancher/k3s/agent/etc/cni/net.d`, `/var/lib/rancher/k3s/data/cni`). With `flannel-backend: none` it writes no CNI section at all, and containerd falls back to `/etc/cni/net.d` and `/opt/cni/bin`. Cilium uses the chart's defaults for that reason. Pointing it at k3s's paths leaves every node `NotReady` with `cni plugin not initialized`, though the agents run fine.

**The agents reach the API through `svc:labk3s`.** `k8sServiceHost: labk3s.sphinx-map.ts.net`, port 6443, not the `kubernetes` ClusterIP. A host-network process that connects to `10.43.0.1` picks its source address by the route to `10.43.0.1`, which is the default route on `eth0`, so it takes the LAN address. kube-proxy's DNAT then sends the SYN out `tailscale0` to `100.67.145.122:6443`. When its masquerade misses, the packet reaches the tailnet with a `192.168.0.x` source and Tailscale drops it. During the cutover the agents' `config` init container timed out that way on two nodes, while `curl` from a shell on the same node worked. A direct connection to `svc:labk3s` routes over `tailscale0` with the node's tailnet address, and the name is a `tls-san` of the API's certificate.

## What changed

- **One more port between the nodes.** tcp 4240, Cilium's health checks, in `api:labk3s-node-mesh`. Its ICMP probes already pass the tailnet.
- **NetworkPolicies are enforced now.** k3s's policy controller was off (`disable-network-policy: true`), so the Argo CD chart's NetworkPolicies in `argocd` were never enforced. Cilium enforces them. They allow what Argo CD needs and leave metrics ports open.
- **Interfaces.** `cilium_vxlan`, `cilium_host` and one `lxc*` per pod, where flannel had `flannel.1` and `cni0`.
- **VLAN frames.** The LAN delivers 802.1Q-tagged frames to `eth0` (mDNS from another VLAN). Cilium's datapath drops those by default; `bpf.vlanBypass: [0]` hands them to the kernel as before.
- **Out-of-service nodes.** The agent tolerates every NoSchedule taint but only the usual NoExecute ones, so it skips a node tainted `node.kubernetes.io/out-of-service` ([Take a node out of service](../how-to/take-a-node-out-of-service.md)).
- **Debugging.** `cilium-dbg status` and `hubble observe` run inside the agent pod on a node (Hubble over its unix socket; it has no TCP listener): [Check the pod network](../how-to/check-the-pod-network.md).

## Metrics and network policy

Metrics are on as on specht-labs: agent, operator and Hubble, each with a ServiceMonitor that Alloy reads, so the shared Cilium dashboards and alerts cover labk3s too. The ServiceMonitor CRDs come from the `prometheus-operator-crds` Application; no Prometheus Operator runs. Alloy scrapes the agents on the nodes' tailnet addresses, so tcp 9962, 9963 and 9965 are in the node mesh.

Network policy for both clusters comes from the Backstage catalog through the Cilium plugin, rolled out in audit mode before anything is denied (labk3s's since 2026-11-29). How that works, how to allow a flow, and the runbook for Cilium's alerts are in the [Cilium docs](https://backstage.k8s.specht-labs.de/docs/default/component/cilium/). labk3s's policy renders FQDN destinations as the world ([labk3s: a policy without an L7 proxy](https://backstage.k8s.specht-labs.de/docs/default/component/cilium/explanation/labk3s-without-an-l7-proxy/)).

## The DNS outage of 2026-11-29 {#dns-proxy-outage}

With the L7 proxy running, the policy definition was switched to `l7Proxy: true` (k8s-deployment `826ba83f`) and the render applied at 20:27 UTC (#1995): `default-deny` sent every pod's DNS through Cilium's DNS proxy (`rules.dns`, `matchPattern: "*"`), even in audit mode. Hubble showed the queries reaching the proxy (`to-proxy FORWARDED`) and nothing after: no answer came back, and every lookup in the cluster timed out, `kubernetes.default` included. Argo CD's repo server couldn't resolve anything either, so Argo couldn't sync the fix.

Recovery, 20:35 to 20:40: both commits reverted on main (`113c1204`, `c1a48230`), the reverted policies applied by hand (`kustomize build apps/cilium-network-policies/cluster/labk3s | kubectl apply --server-side --field-manager=argocd-controller --force-conflicts`), and in parallel the Cilium docs' break-glass (the two Argo apps' sync paused, `default-deny` deleted). DNS answered again from 20:39.

Not the kernel: the stock Pi 5 kernel on `clusterpi-leader` failed the same way, and both kernels have the TPROXY and socket-match modules loaded. Open: why the proxy's upstream answers don't come back on this cluster (transparent mode with k3s's kube-proxy is the first suspect). Until that is understood on a single test policy, labk3s's policy stays at `l7Proxy: false`.

## Bootstrapping a new cluster

Argo CD can't install the CNI: its own pods need one to start. On a cluster with no Cilium DaemonSet, `argocd-seed` applies `apps/cilium/cluster/labk3s` first, then Argo CD, both from the same checkout. Argo CD's `cilium` Application takes over afterwards. On a live cluster the seed never runs.

## Cutting over

flannel and Cilium can't run side by side here: both want udp 8472 (Cilium's agent logs `creating vxlan device cilium_vxlan: ... address already in use` while `flannel.1` exists), and k3s turns flannel off for the whole cluster at once. So the switch was one window: k3s to `flannel-backend: none`, Cilium applied, then every node rebooted to clear `flannel.1`, `cni0` and flannel's iptables chains, and every pod started again with a Cilium address.

A node switched to `flannel-backend: none` stops starting pods at once (`cni plugin not initialized`), so Buckle's drains have nowhere to put the evicted pods, and Argo CD itself goes `Pending`. Cilium had to come from `kubectl apply` of the rendered overlay, not from Argo CD. Steps, times and what went wrong are in the [history](history.md).
