# Groups

The policy's groups are Backstage Groups in the private
[SpechtLabs/backstage_resources `catalog/org.yaml`](https://github.com/SpechtLabs/backstage_resources/blob/main/catalog/org.yaml).
A Group's `specht-labs.de/tailnet-group` annotation is its name in the
policy; a member User's `specht-labs.de/tailnet-login` is the login that
appears in it. Membership lives only there; see
[Add or remove a person](../how-to/add-or-remove-a-person.md).

| Policy group | Backstage Group | What it gets |
|---|---|---|
| `group:admins` | `tailnet-admins` | everything (`grant-admins-everything`); SSH everywhere Buckle reaches, root on the Pi clusters and Home Assistant, root in check mode elsewhere; cluster-admin through TKA; tsidp admin UI and client registration; `buckle-admins`, `grafana-admins` and `argocd-admins` claims; the smart-home devices' web UI |
| `group:sre` | `tailnet-sre` | SSH to the Ceph hosts, compute blades, labk3s nodes and Buckle hosts, always in check mode (8 h), root included; `svc:buckle` UI with the `buckle-readers` claim (read only); `svc:argocd`, `svc:lab-gateway` (the labk3s Argo CD at `argo.lab.specht-labs.de`); `svc:backstage`; `svc:labk3s`; cluster-admin through TKA; Argo CD sign-in through tsidp, read only (`argocd-viewers` claim); the `grafana-viewers` claim (Grafana Viewer) |
| `group:vpn` | `tailnet-vpn` | the exit nodes (`autogroup:internet`) and the Mullvad exit nodes (node attribute `mullvad`) |
| `group:synology-users` | `tailnet-synology-users` | `svc:nas` (443, 5001, 6690), `svc:stream`, `svc:sleeve`, `svc:needle`, `svc:lathe`; Synology and sleeve sign-in through tsidp (`sleeve-users` claim) |
| `group:hass-users` | `tailnet-hass-users` | `svc:hass` (443, 8123) |

Every member also gets what `autogroup:member` gets: tsidp sign-in
(`tag:tsidp` tcp:443), Tailscale SSH to their own devices (root in check
mode) and their own devices' web UI on 5252.

Members today: `cedi@github` is in every group but `group:sre`, and one
more person is in `group:sre`. Two more people's logins are in `group:vpn`
and `group:synology-users`, one of them also in `group:hass-users`; see
`org.yaml` or the Groups section of Backstage's Tailscale page for names.

Don't put an admin in `group:sre`. Admins already get everything SREs do,
and when an admins' accept rule and `ssh-sre-infra` (check mode) both match,
Tailscale picks check: `test-ssh-nuc` fails.

The policy's tests name Users as `user:<name>` (`user:cedi`, `user:moritz`):
renaming a User breaks them.
