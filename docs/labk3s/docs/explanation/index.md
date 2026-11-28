# Explanation

- [k3s over the tailnet](k3s-over-the-tailnet.md): why node addresses, the pod network and the API all run over Tailscale, the MTU, the advertise-address trick, and why a change to how nodes connect must hit all of them at once.
- [Cilium as the CNI](cilium.md): why Cilium runs without Envoy or kube-proxy replacement, what stayed as it was under flannel, and how a new cluster gets a CNI before Argo CD.
- [Buckle and Argo CD](buckle-and-argo-cd.md): where the line between the two runs, and why the root Application belongs to Buckle.
- [History](history.md): from k3s-ansible on the LAN to Buckle, and the move onto the tailnet on 2026-11-26.
