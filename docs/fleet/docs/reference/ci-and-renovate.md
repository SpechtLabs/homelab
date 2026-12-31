# CI and Renovate

All of CI is one workflow, [`ci.yml`](https://github.com/SpechtLabs/homelab/blob/main/.github/workflows/ci.yml), on PRs and pushes to `main`. Its `changes` job
looks at the changed files and starts only the jobs below that the change needs; a change to
`ci.yml` itself starts all of them. `CI OK` runs last, always, and is the one required check on
`main` (ruleset `tailscale needs CI`): it passes when every other job passed or was skipped, and
fails on a failed or cancelled one. Renovate merges its own PRs only after every check on the PR
passed, and a merge to `main` is a fleet rollout.

## Jobs

| Job | Runs when the change touches | What it checks |
|---|---|---|
| `k3s-one-minor` | `vars/versions.yaml` (PRs only) | `k3s_version` moves at most one minor from `main` |
| `buckle` | anything but `docs/` and Markdown | `buckle validate --config .` with `--facts` for every `fixtures/facts/*.json` (dry plan per host); the same again with the pinned linux-amd64 binary under `qemu-x86_64 -cpu Nehalem` |
| `scripts` | `modules/nut-server/`, `modules/unifi/`, `mise.toml` | `mise run test-nut-wake`, `mise run test-unifi-site` |
| `docs` | Markdown, `docs/`, the markdownlint and link-check configs, `mise.toml`, any deleted or renamed file | `mise run docs`: Markdown lint, links, every TechDocs site under `docs/` built strict |
| `renovate-config` | `renovate.json` | `renovate-config-validator --strict` |
| `tailscale-policy` | `tailscale/policy.hujson` | Tests the tailnet policy on PRs, applies it on `main` ([tailnet docs](https://backstage.k8s.specht-labs.de/docs/default/system/tailnet/)) |
| `CI OK` | always | every job above passed or was skipped |

The Nehalem run exists because Buckle 2.14.0's amd64 build used instructions the NUC's Celeron
(x86-64-v2, no AVX) lacks and crashed with SIGILL. The NUC still runs an agent.

Locally, `mise run validate` is the `buckle` job's first step and `mise run docs` the `docs` job.
Neither CI nor a Mac can do a full plan of apt or systemd tasks; that happens on the hosts, in the
rollout.

## Renovate

Rules from [`renovate.json`](https://github.com/SpechtLabs/homelab/blob/main/renovate.json):

| What | Rule |
|---|---|
| Watched pins | Lines in `vars/*.yaml` under a `# renovate: datasource=... depName=...` comment; `dotfiles_ref` by git commit on `main`; the buckle and bladectl pins in `mise.toml` (Renovate's own mise manager, which names them `github:<owner>/<repo>`); GitHub Actions digests |
| Automerge | digest, pin, patch and minor; Renovate merges after checks pass (`platformAutomerge: false`) |
| Release age | third-party GitHub releases wait 3 days, the `mise.toml` CLIs too; `cedi/rpi_exporter` and compute-blade-agent don't wait |
| Majors | automerge once 7 days old, except Buckle majors (disabled) |
| k3s | minors separate from patches, one minor per PR, merged only before 06:00 on Mondays; patches automerge |
| Groups | `buckle` (`buckle_version` + the CLI, matched by both names), `compute-blade-agent` (agent + bladectl, same), GitHub Actions |
| Limits | 2 PRs an hour, 8 open; Europe/Berlin |

Not watched: `ceph_version` and its sha256, Jitsi's packages in `vars/host-meet.yaml`.
