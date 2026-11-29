# Alerts and dashboards

Grafana is Grafana Cloud at <https://spechtlabs.grafana.net>. It evaluates rules against the self-hosted Mimir tenant `mimir-homelab`, where labk3s's Alloy writes with `cluster="labk3s"`. All rules, the SLO and the dashboards are code in SpechtLabs/k8s-deployment under [`apps/grafana-operator/cluster/specht-labs/`](https://github.com/SpechtLabs/k8s-deployment/tree/main/apps/grafana-operator/cluster/specht-labs); edits made in the UI get overwritten. A rule with `severity: critical` pages, anything else notifies.

## SLO

| SLO | Objective | Measures | File |
|---|---|---|---|
| *Homelab — labk3s API availability* (`hlk3sapiavail`) | 99.5 % over 28 d | `probe_success{job="blackbox", service="labk3s-api"}`: isa's blackbox probe of `https://labk3s.sphinx-map.ts.net:6443/readyz` every 30 s, module `http_401_insecure` (a `401` counts as up) | [`slos/homelab-labk3s-api-availability.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/grafana-operator/cluster/specht-labs/slos/homelab-labk3s-api-availability.yaml) |

Its generated alerts, in the folder *Grafana SLO*:

| Alert | Severity |
|---|---|
| Homelab — labk3s API availability - Error Budget Burn Rate is Very High | critical (fast burn) |
| Homelab — labk3s API availability - Error Budget Burn Rate is High | warning (slow burn) |

The probe itself is defined in this repo: `o11y_probes` in [`vars/group-o11y-collector.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/group-o11y-collector.yaml).

## Alert rules

Group `labk3s-platform`, folder *Infrastructure > Kubernetes Platform*, label `service: labk3s`, in `grafanaalertrules-labk3s.yaml` (same [directory](https://github.com/SpechtLabs/k8s-deployment/tree/main/apps/grafana-operator/cluster/specht-labs)). The same checks specht-labs has, on `cluster="labk3s"`, and six for labk3s's etcd:

| Rule | For | Severity | Fires when |
|---|---|---|---|
| labk3s — telemetry missing | 10m | critical | no kubelet scrape from labk3s (`up{job="integrations/kubernetes/kubelet"}`), or the query fails |
| labk3s — node NotReady | 10m | warning | a node's `Ready` condition isn't true; nodes tainted `node.kubernetes.io/out-of-service` don't count |
| labk3s — pod restarting repeatedly | 0s | warning | a container restarted more than 3 times in 6 h |
| labk3s — pod not ready | 15m | warning | a pod that hasn't finished is Pending or not Ready, except on an out-of-service node |
| labk3s — volume almost full | 30m | warning | a PVC not on `ceph-rbd` has under 10 % free (for `local-path`, the node's disk) |
| labk3s — Argo CD app unhealthy | 30m | warning | `argocd_app_info` health is Degraded, Missing or Unknown |
| labk3s — Argo CD app out of sync | 1h | warning | `argocd_app_info` sync status is OutOfSync |
| labk3s — etcd has no leader | 1m | critical | a member's `etcd_server_has_leader` is 0 |
| labk3s — etcd member missing | 10m | warning | fewer than 3 members report with a leader (over 2 min); no data at all alerts too |
| labk3s — etcd leader keeps changing | 0s | warning | more than 3 leader elections in 1 h (`etcd_server_leader_changes_seen_total`) |
| labk3s — etcd disk slow | 10m | warning | a member's WAL fsync p99 is over 100 ms (NVMe does about 1.5 ms) |
| labk3s — etcd database near its quota | 30m | warning | a member's database is over 80 % of its 2 GiB quota |
| labk3s — etcd proposals failing | 5m | warning | more than 5 failed proposals in 15 min (`etcd_server_proposals_failed_total`) |

The etcd rules (uids `lab-etcd-*`, since 2026-11-29) read `job="etcd"`, `instance="<server>:2381"`: each server's own Alloy scrapes its member's metrics on `127.0.0.1:2381` (var `o11y_role_scrapes`) and writes them to `mimir-homelab`, not the in-cluster collector.

The Argo CD rules read the application controller's metrics, which k8s-monitoring scrapes through pod annotations (`controller-metrics.patch.yaml` in [`apps/argocd/cluster/labk3s`](https://github.com/SpechtLabs/k8s-deployment/tree/main/apps/argocd/cluster/labk3s)); the chart's ServiceMonitors stay deleted there: since 2026-11-29 labk3s has the CRDs (Application `prometheus-operator-crds`), and keeping both would scrape the controller twice. No certificate rule: cert-manager on labk3s issues nothing that matters (one leftover CAPI webhook cert).

Group `ceph-health`, folder *Infrastructure > Ceph*, label `service: ceph-csi`, in [`grafanaalertrules-ceph.yaml`](https://github.com/SpechtLabs/k8s-deployment/blob/main/apps/grafana-operator/cluster/specht-labs/grafanaalertrules-ceph.yaml):

| Rule | For | Severity | Fires when |
|---|---|---|---|
| Ceph CSI — no provisioner | 5m | critical | `sum(csi_liveness{cluster="labk3s", job="ceph-csi-rbd/provisioner"})` is below 1 |
| Ceph CSI — node plugin missing | 10m | warning | fewer live node plugins than labk3s nodes that aren't out of service |
| Ceph CSI — volume operations failing | 15m | warning | CSI sidecar operations return a non-OK gRPC status |
| Ceph CSI — PVC over 85% full | 15m | warning | a `ceph-rbd` PVC uses more than 85 % of its capacity |

What to do: [Respond to a labk3s alert](../how-to/respond-to-a-labk3s-alert.md), one section per rule; each rule's `runbook_url` links there (the Ceph CSI ones to the Ceph docs).

## Cilium

Cilium's agent (:9962), operator (:9963) and Hubble (:9965) metrics come through their ServiceMonitors, which Alloy reads (`prometheusOperatorObjects`), with `cluster="labk3s"` and the same metric list as specht-labs. The Cilium dashboards, SLOs and alert rules cover both clusters and are documented with the Cilium component: [Cilium docs](https://backstage.k8s.specht-labs.de/docs/default/component/cilium/), with the runbook *Respond to a Cilium alert*. labk3s runs Cilium's L7 proxy since 2026-11-29, but its network policy doesn't send DNS through the DNS proxy ([the DNS outage](../explanation/cilium.md#dns-proxy-outage)), so its DNS series stay empty.

## Dashboards

| Dashboard | Folder | UID | Shows |
|---|---|---|---|
| [Ceph CSI (RBD)](https://spechtlabs.grafana.net/d/ceph-csi-rbd) | Infrastructure > Ceph | `ceph-csi-rbd` | driver health, CSI operations, PVC usage, the `k3s` pool |
| Raspberry Pi Fleet | Infrastructure > Providers | `be3ouz53blwqoc` | the Pis' hardware, including the labk3s nodes |

Logs from pods and nodes are in Loki (tenant `homelab`), filtered by `cluster="labk3s"`.

## In Buckle

Each node's page in the Buckle UI (<https://buckle.sphinx-map.ts.net>) shows its health checks live; the list is in [k3s configuration](k3s-configuration.md#health-checks).
