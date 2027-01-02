# Tailscale Services

Every Tailscale Service on `sphinx-map.ts.net`, reached as
`<name>.sphinx-map.ts.net`. VIPs as of 2026-11-26; the source of truth is
`dig +short <name>.sphinx-map.ts.net`. A VIP lasts as long as the Service
exists, whichever host serves it.

| Service | VIP | Served by | Ports | Who (besides `group:admins`, who reach everything) |
|---|---|---|---|---|
| `svc:buckle` | 100.120.125.116 | isa | tcp:443 (UI, API), tcp:7700 (agents' gRPC, PROXY v2) | 443: `group:sre`; 7700: `tag:buckle-agent` |
| `svc:nut` | 100.65.115.181 | isa | tcp:3493 | `tag:buckle-agent` |
| `svc:nas` | 100.87.152.84 | nas-elbschloss | tcp:443 (DSM), tcp:5001 (DSM HTTPS, mobile apps), tcp:6690 (Drive) | `group:synology-users` (all three); `tag:o11y-collector` (443) |
| `svc:stream` | 100.115.192.64 | nas-elbschloss | tcp:443 (Jellyfin) | `group:synology-users`, `tag:o11y-collector` |
| `svc:sleeve` | 100.114.158.56 | nas-elbschloss | tcp:443 (sleeve) | `group:synology-users` |
| `svc:needle` | 100.73.209.75 | nas-elbschloss | tcp:443 (needle and Navidrome) | `group:synology-users` |
| `svc:lathe` | 100.69.217.64 | nas-elbschloss | tcp:443 (lathe) | `group:synology-users` |
| `svc:node-exporter` | 100.118.146.244 | nas-elbschloss | tcp:9100 | `tag:o11y-collector` |
| `svc:nfs` | 100.123.239.59 | nas-elbschloss | tcp:2049 (NFS v4.1) | `tag:buckle-server`, `tag:k3s-server` (nightly backups, [`modules/nas-backup`](https://github.com/SpechtLabs/homelab/blob/main/modules/nas-backup/module.yaml)) |
| `svc:hass` | 100.81.129.181 | hass-elbschloss (Home Assistant add-on's `services:`) | tcp:443 (HTTPS), tcp:8123 (plain HTTP) | `group:hass-users`, `tag:o11y-collector` |
| `svc:labk3s` | 100.67.145.122 | clusterpi-leader, blade-pi1, blade-pi2 (each while its API is ready) | tcp:6443 (k3s API, passed through) | `group:sre`, `tag:k3s-node`, `tag:o11y-collector` |
| `svc:lgtm` | 100.102.186.94 | specht-labs `tailnet-ingress` (specht-labs-ingress-0/1) | tcp:80 | `tag:buckle-agent`, `tag:o11y-agent`, `tag:o11y-collector`, `tag:smarthome` |
| `svc:argocd` | 100.93.249.30 | specht-labs `tailnet-ingress` | tcp:443 (TLS passthrough) | `group:sre` |
| `svc:backstage` | 100.93.117.9 | specht-labs `tailnet-ingress` | tcp:443 | `group:sre` |
| `svc:lab-gateway` | 100.125.172.162 | labk3s `tailnet-ingress` (labk3s-ingress-0/1) | tcp:443 (the lab Gateway's Envoy; `*.lab.specht-labs.de` points here) | `group:sre`, `tag:backstage` |

## Where each one is defined

| Service | Definition (ports) | Auto approver | Serve config | Grants from |
|---|---|---|---|---|
| `svc:buckle` | admin console | `approve-buckle`: `tag:buckle-server` | by hand on isa ([`bootstrap/README.md`](https://github.com/SpechtLabs/homelab/blob/main/bootstrap/README.md)) | `api:buckle-api`, `api:buckle-agent-api` ([`modules/buckle-server/catalog-info.yaml`](https://github.com/SpechtLabs/homelab/blob/main/modules/buckle-server/catalog-info.yaml)) |
| `svc:nut` | admin console | `approve-nut`: `tag:nut-server` | [`modules/nut-server`](https://github.com/SpechtLabs/homelab/blob/main/modules/nut-server/module.yaml) | `api:nut` |
| `svc:nas`, `svc:stream`, `svc:sleeve`, `svc:needle`, `svc:lathe`, `svc:node-exporter`, `svc:nfs` | admin console | `approve-nas`: `tag:nas` | by hand on the NAS ([`nas/README.md`](https://github.com/SpechtLabs/homelab/blob/main/nas/README.md)) | [`nas/catalog-info.yaml`](https://github.com/SpechtLabs/homelab/blob/main/nas/catalog-info.yaml) |
| `svc:hass` | admin console | `approve-hass`: `tag:hass-server` | the Home Assistant Tailscale add-on | `api:home-assistant-api` ([`catalog/home-assistant.yaml`](https://github.com/SpechtLabs/homelab/blob/main/catalog/home-assistant.yaml)) |
| `svc:labk3s` | admin console | `approve-labk3s`: `tag:k3s-server` | [`modules/k3s-server`](https://github.com/SpechtLabs/homelab/blob/main/modules/k3s-server/module.yaml) on each server; `k3s-svc` advertises it once the local `/readyz` is ok and drains it when k3s stops | `api:labk3s-kubernetes-api` |
| `svc:lgtm`, `svc:argocd`, `svc:backstage` | the operator, from the Kubernetes Service | `approve-specht-labs-ingress`: `tag:specht-labs-ingress` | [`tailnet-services.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/envoy-gateway/cluster/specht-labs/tailnet-services.yaml) | `api:loki-push`, `mimir-remote-write`, `tempo-otlp`, `argocd-api`, `backstage-web` |
| `svc:lab-gateway` | the operator, from the Kubernetes Service | `approve-labk3s-ingress`: `tag:labk3s-ingress` | [`tailnet-service.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/envoy-gateway/cluster/labk3s/tailnet-service.yaml) | `api:lab-gateway-https`, `api:argocd-labk3s-api`, `api:argocd-labk3s-web` |

Auto approvers are in [`tailscale/policy/auto-approvers.yaml`](https://github.com/SpechtLabs/homelab/blob/main/tailscale/policy/auto-approvers.yaml).

## Behaviour per host

- isa, clusterpi-leader and hass-elbschloss (Tailscale 1.104.x) keep a
  Service's unserved ports closed.
- The NAS (Tailscale 1.98.4, DSM's package) passes every port of a Service
  address through to the device: `nas.<tailnet>:8096` reaches Jellyfin.
  Grants to its Services list ports. On the NAS, `tailscale serve status`
  prints "No serve config"; `serve get-config --all` shows the Services.
- `svc:nas` has no port 80.
- `svc:labk3s` has a host per k3s server since 2026-11-29. Tailscale sends a
  new connection to one of a Service's hosts without checking that it
  serves, so each server takes part only while its API answers:
  `k3s.service` runs `k3s-svc advertise` after start (waits up to 5 min for
  the local `/readyz`, then `tailscale serve advertise svc:labk3s`) and
  `k3s-svc drain` when it stops. Drain keeps existing connections and
  refuses new ones. On a server,
  `tailscale debug prefs | grep -A3 AdvertiseServices` lists `svc:labk3s`
  while it's advertised.
- `svc:lab-argocd` and `svc:labk3s-argocd-api`, the labk3s Argo CD's UI and
  API, were retired on 2026-11-29. Both are behind `svc:lab-gateway` now, at
  `https://argo.lab.specht-labs.de`.
- The specht-labs Services map only the VIP's IPv4 address (the cluster is
  IPv4-only), so their DNS records are A records only.
