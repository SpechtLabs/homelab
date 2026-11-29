# Explanation

- [The control plane](control-plane.md): three servers with embedded etcd, quorum, why `cluster-init` is on one server only, how `svc:labk3s` reaches a server, what a server reboot does, and where the snapshots come from.
- [k3s over the tailnet](k3s-over-the-tailnet.md): why node addresses, the pod network and the API all run over Tailscale, the MTU, the advertise-address trick, and why a change to how nodes connect must hit all of them at once.
- [Cilium as the CNI](cilium.md): Cilium with its L7 proxy but without kube-proxy replacement, what stayed as it was under flannel, and how a new cluster gets a CNI before Argo CD.
- [The lab Gateway](lab-gateway.md): one Tailscale Service, `svc:lab-gateway`, in front of Envoy Gateway for every app on `*.lab.specht-labs.de`, and how access control splits between the tailnet policy and Cilium.
- [The 48-bit kernel](kernel-va48.md): why the Pi 4 and CM4 nodes boot a rebuild of the stock kernel with 48-bit addresses (Envoy), where it's built, and how Renovate and Buckle keep it current.
- [Buckle and Argo CD](buckle-and-argo-cd.md): where the line between the two runs, and why the root Application belongs to Buckle.
- [History](history.md): from k3s-ansible on the LAN to Buckle, the move onto the tailnet on 2026-11-26, Cilium and the three servers on 2026-11-29.
