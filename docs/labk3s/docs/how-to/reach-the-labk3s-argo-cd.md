# Reach the labk3s Argo CD

Use this when you want to see sync status, diffs or logs of the apps on labk3s, or when Backstage's Argo CD cards for labk3s are empty.

**Before you start:** you're on the tailnet as a member of `group:admins` or `group:sre`. Both get the UI; only admins get write access.

## The UI

1. Open <https://argo.lab.specht-labs.de>.
2. Click **Log in via Tailscale**. Dex sends you to tsidp (`idp.sphinx-map.ts.net`), which signs you in by your tailnet identity.
   You should land on the Applications list with `1-meta-labk3s` and its children.

Who gets what comes from the RBAC patch in [`apps/argocd/cluster/labk3s/kustomization.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/argocd/cluster/labk3s/kustomization.yaml): `cedi` (in its three spellings) is `role:org-admin`, everyone else falls back to `policy.default: role:readonly` from the base values. The UI's web terminal works because the `argocd-server` Role gets `pods/exec`.

`argo.lab.specht-labs.de` is one of the `*.lab.specht-labs.de` names, a Cloudflare A record for `svc:lab-gateway` (100.125.172.162), the [lab Gateway](../explanation/lab-gateway.md). The Gateway passes TLS through by SNI to `argocd-server`, which serves a Let's Encrypt certificate from the secret `argocd-server-tls`. Argo CD's `url` and Dex's callback use the same name, and tsidp's client "Lab ArgoCD" lists only `https://argo.lab.specht-labs.de/api/dex/callback`.

Until 2026-11-29 the UI was `https://lab-argocd.sphinx-map.ts.net` (`svc:lab-argocd`). That name no longer exists.

## The API (what Backstage uses)

Backstage on specht-labs reads the labk3s Argo CD through the same Gateway. Its `/argocd/labk3s` proxy sends each request to the egress proxy Service `lab-gateway` in namespace `backstage` (`tailscale.com/tailnet-fqdn: lab-gateway.sphinx-map.ts.net`, `tag:backstage`, k8s-deployment `apps/backstage/cluster/specht-labs/lab-gateway-egress.yaml`) with the header `host: argo.lab.specht-labs.de`. Node takes the TLS server name from the Host header, so the Gateway routes the request by SNI and the Let's Encrypt certificate verifies (`secure: true`). It uses the read-only `backstage` account's token (`ARGOCD_LABK3S_TOKEN`, k8s-deployment `apps/backstage/cluster/specht-labs/argocd.secret.yaml`).

Who may connect: `group:admins`, `group:sre` and `tag:backstage` have tcp:443 to `svc:lab-gateway`. The grants come from `api:argocd-labk3s-web` and `api:argocd-labk3s-api`, which both name `svc:lab-gateway` as their `specht-labs.de/tailnet-dst`. Inside labk3s only the lab Gateway's Envoy reaches `argocd-server`: the component `argocd-labk3s` has `dependsOn: resource:lab-gateway`, and the Cilium policy is rendered from it.

Until 2026-11-29 Backstage used its own Tailscale Service, `svc:labk3s-argocd-api` (the Service `argocd-server-tailnet-svc`), through the egress `lab-argocd`. Both are retired.

## Check it worked

```sh
dig +short argo.lab.specht-labs.de
curl -s -o /dev/null -w '%{http_code}\n' https://argo.lab.specht-labs.de/
```

You should see `100.125.172.162`, then `200`.

## If it didn't

- **The name resolves elsewhere** (`91.98.1.194`, specht-labs's public wildcard): your resolver cached an answer from before the lab record existed. `dig @1.1.1.1 argo.lab.specht-labs.de` shows the live one.
- **The name resolves but times out:** check the ProxyGroup with `kubectl --context labk3s get proxygroup` (should be `ProxyGroupReady`) and its pods in namespace `tailscale` (`tailnet-ingress-0`, `-1`), then the route with `kubectl --context labk3s -n argocd get tlsroute`.
- **Certificate errors:** `kubectl --context labk3s -n argocd get certificate` should be `Ready`; `argocd-server` loads the secret `argocd-server-tls` itself.
- **Login loops or "failed to get token":** Dex can't reach tsidp. labk3s reaches `idp` through the egress Service `k3s-idp-egress` (namespace `tailscale`, `tag:tsidp-client`). Dex used to give up for good when tsidp was down at its start; it now has startup and liveness probes on `/healthz/live`, so kubelet restarts it. If it's still stuck, delete the Dex pod in `argocd` (a pod delete isn't drift; Argo CD doesn't revert it).
- **Backstage's labk3s cards are empty:** on specht-labs, `kubectl -n backstage get service lab-gateway -o jsonpath='{.spec.externalName}'` should name the operator's proxy, not `placeholder`. The proxy only learns the Service's address once `tag:backstage`'s grant to `svc:lab-gateway` is in the policy.
- **Port-forward as a last resort:** `kubectl --context labk3s -n argocd port-forward service/argocd-server 8080:443`, then <https://localhost:8080>. The certificate is for `argo.lab.specht-labs.de`, so the browser warns about the name. The `admin` user's first password is in the Secret `argocd-initial-admin-secret`, which still exists on labk3s.

!!! warning "Don't re-create the Gateway's Service"
    Never delete or rename the Service `envoy-gateway-system/lab-gateway-tailnet`, and don't change its `tailscale.com/hostname` or `tailscale.com/proxy-group`. The operator deletes `svc:lab-gateway` with it, and a new one gets a new VIP, which breaks the DNS record for every `*.lab.specht-labs.de` name, Argo CD's included.
