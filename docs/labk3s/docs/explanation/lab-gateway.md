# The lab Gateway

Since 2026-11-29 labk3s has one way in from the tailnet for its apps: the Tailscale Service `svc:lab-gateway` in front of Envoy Gateway, for every name under `*.lab.specht-labs.de`. specht-labs's tailnet Gateway (`*.k8s.specht-labs.de`) works the same way. The manifests are in k8s-deployment [`apps/envoy-gateway/cluster/labk3s`](https://github.com/SpechtLabs/k8s-deployment/tree/main/apps/envoy-gateway/cluster/labk3s).

```mermaid
flowchart LR
  client["tailnet client<br>(admin, SRE, another cluster)"] -->|"https://argo.lab.specht-labs.de<br>tcp:443"| vip["svc:lab-gateway<br>100.125.172.162"]
  vip --> pg["ProxyGroup tailnet-ingress<br>(2 proxies)"]
  pg -->|":10443"| envoy["Envoy (2 replicas)<br>Gateway lab"]
  envoy -->|"TLS passthrough (SNI)"| argo["argocd-server"]
  envoy -->|"HTTPS, wildcard cert"| app["other apps (HTTPRoute)"]
```

## Why one entry point

Until 2026-11-29, every app that the tailnet reached had a Tailscale Service of its own (`svc:lab-argocd` for the Argo CD UI, `svc:labk3s-argocd-api` for its API), each with a VIP, an autoApprovers entry and grants. Every new app meant a tailnet policy change, a new VIP and, for an Ingress, a certificate per Tailscale name.

With one Gateway:

- **The tailnet policy gates the cluster, not each app.** Every lab app's API entity names `svc:lab-gateway` as its tailnet destination, so the rendered policy has one grant per consumer to `svc:lab-gateway` tcp:443, and nothing new per app.
- **Cilium does the fine-grained part**, from the same catalog relations: the lab Gateway's Envoy may reach an app only if the app's component `dependsOn: resource:lab-gateway`, and only on the app's own `specht-labs.de/cilium-ports`. The network policy plugin renders that leg ([Cilium docs](https://backstage.k8s.specht-labs.de/docs/default/component/cilium/)).
- **Names are ordinary DNS.** `*.lab.specht-labs.de` is a wildcard A record on Cloudflare pointing at the VIP, with one Let's Encrypt wildcard certificate, instead of a MagicDNS name per app.

What it gives up: the tailnet policy can no longer say "this caller may reach app A but not app B" on its own. A caller that reaches `svc:lab-gateway` reaches the Gateway; which apps it can then use is up to the apps' own login (Argo CD's tsidp SSO) and, for traffic from another cluster's pods, that cluster's Cilium policy on its side. labk3s's Cilium can't tell tailnet callers apart: they all arrive from the ProxyGroup's pods.

## The pieces

| Piece | Where | What |
|---|---|---|
| Envoy Gateway | Argo app `envoy-gateway`, chart `gateway-helm` 1.10.0 | The controller and the Gateway API CRDs (experimental channel, for TLSRoute) |
| GatewayClass `envoy-lab`, EnvoyProxy `lab` | `gatewayclass.yaml`, `envoyproxy.yaml` | Two Envoy replicas on different nodes, ClusterIP only |
| Gateway `lab` | `gateway.yaml` | `https` (HTTPS on 443 for `*.lab.specht-labs.de`, terminated with the wildcard certificate, for HTTPRoutes) and `tls` (TLS passthrough on 443 by SNI, for TLSRoutes) |
| Certificate `lab-wildcard` | `certificate.yaml` | `*.lab.specht-labs.de` and `lab.specht-labs.de` from `letsencrypt-prod` (DNS-01 on Cloudflare, Argo app `cluster-issuer`) |
| Service `lab-gateway-tailnet` | `tailnet-service.yaml` | `type: LoadBalancer`, class `tailscale`, on the `tailnet-ingress` ProxyGroup: the Tailscale Service `svc:lab-gateway`, tcp:443 to Envoy's :10443 |
| DNS | Argo app `external-dns` (labk3s's own) | A records `*.lab.specht-labs.de` and `lab.specht-labs.de` to the VIP, TXT owner `labk3s` |

Envoy needs a 48-bit address space; on the Pi 4 and CM4 nodes that's the [48-bit kernel](kernel-va48.md). k3s's own Gateway API CRDs are switched off (`disable: gateway-api-crd`): k3s 1.37 installs the standard channel with an admission policy that refuses the experimental CRDs Envoy Gateway brings.

## TLS: terminated or passed through

The `https` listener terminates TLS with the wildcard certificate and routes HTTP by host and path (HTTPRoute). That's the default for an app: it serves plain HTTP inside the cluster.

The `tls` listener passes TLS through untouched and routes by SNI (TLSRoute). The app terminates TLS itself, with its own certificate for its name. Argo CD works this way, as on specht-labs: `argocd-server` serves the web UI, REST and gRPC on one port, and loads a cert-manager certificate from the secret `argocd-server-tls` on its own.

A hostname matches the more specific listener: `argo.lab.specht-labs.de` has a TLSRoute on `tls`, every other name under the wildcard goes to `https`.

## DNS

labk3s runs its own external-dns. It reads only the annotations on labk3s's LoadBalancer Services, which today means the lab Gateway's: `external-dns.kubernetes.io/hostname: "*.lab.specht-labs.de,lab.specht-labs.de"` and `external-dns.kubernetes.io/target` pinned to the VIP (without the target it would publish a CNAME to the MagicDNS name from the Service's status). Its TXT registry owner is `labk3s`, specht-labs's is `specht-labs-v2`: neither touches the other's records. Its domain filter is the zone `specht-labs.de`, not `lab.specht-labs.de`: Cloudflare's provider matches zones against the filter, and a subdomain filter matches none, so every record was skipped with only a debug message (found 2026-11-29).

The records are public, and point at a tailnet address: only tailnet members can connect.

## Moving the old entry points behind it

| Entry point | Since | Behind the Gateway |
|---|---|---|
| Argo CD UI, `svc:lab-argocd` (`https://lab-argocd.sphinx-map.ts.net`) | 2026-11-25 | Done 2026-11-29: the UI is `https://argo.lab.specht-labs.de`. Argo CD's `url` and Dex's callback use that name, and tsidp's client "Lab ArgoCD" lists only `https://argo.lab.specht-labs.de/api/dex/callback`. The Tailscale Ingress `argocd-server` and with it `svc:lab-argocd` were deleted (k8s-deployment `3bedd01c`), and its autoApprovers entry went (homelab `37a34b8`) |
| Argo CD API for Backstage, `svc:labk3s-argocd-api` | 2026-11-25 | Done 2026-11-29: Backstage on specht-labs goes through its egress proxy `backstage/lab-gateway` to `svc:lab-gateway` and sends `host: argo.lab.specht-labs.de`, so the Gateway routes it by SNI and the Let's Encrypt certificate verifies (k8s-deployment `aa2280e1`). `svc:labk3s-argocd-api` and its Service `argocd/argocd-server-tailnet-svc` are retired |

The labk3s `tailnet-ingress` ProxyGroup (`tag:labk3s-ingress`) now serves only `svc:lab-gateway`. `argocd-server` is reached in the cluster only by the lab Gateway's Envoy: the component `argocd-labk3s` has `dependsOn: resource:lab-gateway`, and Cilium's policy follows from it.
