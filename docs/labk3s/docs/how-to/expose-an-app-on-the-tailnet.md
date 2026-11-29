# Expose an app on the tailnet

Use this when an app on labk3s should be reachable from the tailnet. Since 2026-11-29 that means a name under `*.lab.specht-labs.de` on the lab Gateway ([The lab Gateway](../explanation/lab-gateway.md)): no new Tailscale Service, no tailnet policy change for the entry point, and the wildcard certificate covers the name.

**Before you start:** the app is deployed through k8s-deployment ([Deploy or change an app](deploy-or-change-an-app.md)). Pick its name, `<name>.lab.specht-labs.de`; the wildcard DNS record already points every name there at `svc:lab-gateway`.

Decide who terminates TLS:

| The app serves | Route | Listener |
|---|---|---|
| plain HTTP (most apps) | HTTPRoute; the Gateway terminates TLS with the wildcard certificate | `https` |
| TLS itself, or gRPC and HTTP on one TLS port (Argo CD) | TLSRoute, matched by SNI; the app needs its own certificate for the name | `tls` |

## 1. Route the name to the app (k8s-deployment)

An HTTPRoute in the app's overlay:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: <app>
  namespace: <app namespace>
spec:
  parentRefs:
    - name: lab
      namespace: envoy-gateway-system
      sectionName: https
  hostnames:
    - <name>.lab.specht-labs.de
  rules:
    - backendRefs:
        - name: <app Service>
          port: <Service port>
```

For TLS passthrough, a TLSRoute on `sectionName: tls` with a `cert-manager.io/v1` Certificate for the name in the app's namespace (issuer `letsencrypt-prod`). The labk3s Argo CD is the worked example: [`tlsroute.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/argocd/cluster/labk3s/tlsroute.yaml) and [`certificate.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/argocd/cluster/labk3s/certificate.yaml).

Both listeners accept routes from every namespace; no ReferenceGrant is needed when the route and its backend share a namespace.

## 2. Let the Gateway reach the app (catalog)

labk3s's network policy comes from the catalog. In the app's `catalog-info.yaml`, its component must:

- say where its pods are and what they listen on: `specht-labs.de/cilium-namespaces`, `specht-labs.de/cilium-selector`, `specht-labs.de/cilium-ports` (the container port, not the Service port);
- depend on the Gateway: `dependsOn: [resource:lab-gateway]`.

The network policy plugin turns that into "the lab Gateway's Envoy may reach these pods on these ports". Backstage opens the policy pull request in k8s-deployment; merge it. labk3s's policy is in audit mode, so a missing relation shows as an AUDIT verdict, not a drop.

## 3. Say who may reach it (catalog)

The app's API entity names the Gateway as its tailnet destination:

```yaml
  annotations:
    specht-labs.de/tailnet-dst: svc:lab-gateway
    specht-labs.de/tailnet-ports: tcp:443
    specht-labs.de/tailnet-allow: group:admins, group:sre
```

`group:admins` and `group:sre` already reach `svc:lab-gateway` (`api:lab-gateway-https`). A new consumer (another group, or a component on another cluster with its `specht-labs.de/tailnet-src` tag) gets its grant from this and its `consumesApis`; the policy pull request in this repo carries it.

## Check it worked

```sh
dig +short <name>.lab.specht-labs.de
curl -s -o /dev/null -w '%{http_code}\n' https://<name>.lab.specht-labs.de/
kubectl --context labk3s -n <app namespace> get httproute <app> -o jsonpath='{.status.parents[0].conditions}'
```

`100.125.172.162` (the VIP), your app's status code, and the route `Accepted` and `ResolvedRefs`. A 404 from Envoy means the route didn't attach or doesn't match the name.

## If it didn't

- **The name resolves elsewhere** (`91.98.1.194`, specht-labs's public wildcard): your resolver cached the answer from before the lab record existed. `dig @1.1.1.1` shows the live one.
- **Certificate errors on a passthrough name:** the app serves its own certificate; check its Certificate is `Ready` and the app loaded it.
- **Connection refused or reset under enforcement:** the catalog relation from step 2 is missing; the Cilium docs' *allow a flow* how-to has the details.

## A Tailscale Service of its own

Only when an app can't sit behind the Gateway (a non-HTTP, non-TLS protocol) does it get its own Tailscale Service. None does today: the last one, the Argo CD API's `svc:labk3s-argocd-api`, was retired on 2026-11-29. It takes a Service `type: LoadBalancer` with `loadBalancerClass: tailscale` and the annotation `tailscale.com/proxy-group: tailnet-ingress`, its name in `approve-labk3s-ingress` in [`tailscale/policy/auto-approvers.yaml`](https://github.com/SpechtLabs/homelab/blob/main/tailscale/policy/auto-approvers.yaml), and an API entity with `specht-labs.de/tailnet-dst: svc:<name>`. The lab Gateway's own Service, [`tailnet-service.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/envoy-gateway/cluster/labk3s/tailnet-service.yaml), is built the same way.

!!! warning "Once a Tailscale Service is live"
    Don't delete or rename its Kubernetes Service, and don't change `tailscale.com/hostname` or `tailscale.com/proxy-group`: the operator deletes the Tailscale Service with them and the re-created one gets a new VIP. For `svc:lab-gateway` that also breaks the DNS record, which pins the VIP.
