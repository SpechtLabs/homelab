# Synology NAS

Sources: the `nas-*` modules in
[modules/](https://github.com/SpechtLabs/homelab/tree/main/modules) (but `nas-backup`, which runs on
other hosts) and [nas/catalog-info.yaml](https://github.com/SpechtLabs/homelab/blob/main/nas/catalog-info.yaml);
everything else is DSM's own configuration and isn't in git. Live values read on 2026-11-26.

## Device

| | |
|---|---|
| Model | Synology DS923+ |
| DSM | 7.4.1 (build 90080) |
| LAN | 192.168.0.64 (`bond0`), `nas.local` |
| Tailnet | `nas-elbschloss`, 100.71.201.45, tags `tag:nas`, `tag:tsidp-client`, `tag:buckle-agent` |
| Buckle | host `nas-elbschloss`, group `nas`, phase `nas`; everything in `/volume1/@buckle` |
| Tailscale | DSM package, 1.98.4. Binary `/var/packages/Tailscale/target/bin/tailscale`, LocalAPI socket `/var/packages/Tailscale/var/tailscaled.sock` |
| SSH | `ssh -J cedi@nyx king@nas.local`; `sudo` works for `king` |
| Docker | `/usr/local/bin/docker` (not on `sudo`'s PATH), Compose v2.20.1 |

## Serve config

Buckle keeps it (`modules/nas-serve`, from `serve.json`).

As `sudo /var/packages/Tailscale/target/bin/tailscale serve get-config --all` prints it:

```json
{
  "version": "0.0.1",
  "services": {
    "svc:nas": {
      "endpoints": {
        "tcp:443": "https+insecure://localhost:5001",
        "tcp:5001": "tcp://localhost:5001",
        "tcp:6690": "tcp://localhost:6690"
      }
    },
    "svc:lathe": {
      "endpoints": {
        "tcp:443": "http://127.0.0.1:8338"
      }
    },
    "svc:nfs": {
      "endpoints": {
        "tcp:2049": "tcp://127.0.0.1:2049"
      }
    },
    "svc:needle": {
      "endpoints": {
        "tcp:443": "http://127.0.0.1:4534"
      }
    },
    "svc:node-exporter": {
      "endpoints": {
        "tcp:9100": "tcp://localhost:9100"
      }
    },
    "svc:sleeve": {
      "endpoints": {
        "tcp:443": "http://127.0.0.1:8337"
      }
    },
    "svc:stream": {
      "endpoints": {
        "tcp:443": "http://localhost:8096"
      }
    }
  }
}
```

`get-config` leaves out paths. `svc:needle` has five more handlers, for `/rest`, `/api`, `/auth`,
`/app` and `/share`, which go to the same path on `http://127.0.0.1:4533` (Navidrome).

The node itself serves nothing (`tailscale serve status`: "No serve config"). tailscaled keeps
this in its state file: it survives reboots and package updates, not an uninstall.

The Service definitions in the admin console: `svc:nas` tcp:443, tcp:5001, tcp:6690;
`svc:stream` tcp:443; `svc:sleeve` tcp:443; `svc:needle` tcp:443; `svc:lathe` tcp:443; `svc:node-exporter` tcp:9100; `svc:nfs` tcp:2049.

## Shared folders that matter here

| Path | Holds | Written by |
|---|---|---|
| `/volume1/homelab` | NFS-exported folder | |
| `/volume1/homelab/<name>` | the nightly NAS backups, 14 days each: `buckle` (`buckle-nightly-<date>.db`), `buckle-secrets` and `tsidp` (`.tar.gz`) from isa, `k3s` from clusterpi-leader | `modules/nas-backup` at 02:00 Europe/Berlin, through `svc:nfs` ([vars/backups.yaml](https://github.com/SpechtLabs/homelab/blob/main/vars/backups.yaml)) |
| `/volume1/backup/github-backup` | GitHub repositories and stars | `github-backup`, hourly |
| `/volume1/backup/hass` | Home Assistant's `Automatic_backup_<HA version>_<date>_01.00_<n>.tar` and `_meta.json` | Home Assistant at 01:00, DSM user `hass`, over the LAN |
| `/volume1/docker/<project>` | compose projects | Buckle; the apps' data by the apps |
| `/volume1/Media` | Jellyfin's library (`/data/media` in the container); `Music/` is also Navidrome's, `.sleeve/` is sleeve's inbox and attic, `YouTube/` holds what lathe keeps | sleeve (`Music/`), lathe (`YouTube/`), you |

## NFS

| | |
|---|---|
| Versions on | 2, 3, 4, 4.1 (`/proc/fs/nfsd/versions`: `+2 +3 +4 +4.1 -4.2`) |
| Used | 4.1 only, through `svc:nfs` (tcp:2049) |
| Export rule | per shared folder, DSM: Control Panel > Shared Folder > Edit > NFS Permissions |

`/etc/exports` (DSM writes it):

```text
/volume1/homelab  127.0.0.1(rw,async,no_wdelay,insecure,no_root_squash,insecure_locks,sec=sys,anonuid=1025,anongid=100)
                  ::1(rw,async,no_wdelay,insecure,no_root_squash,insecure_locks,sec=sys,anonuid=1025,anongid=100)
```

`insecure` is DSM's "Allow connections from non-privileged ports". Only the `127.0.0.1` rule
does anything: the serve forward names `127.0.0.1`, because `localhost` is `::1` on the NAS.

Clients:

| Client | Mount | Options |
|---|---|---|
| isa and clusterpi-leader (`nas-backup` module) | `nfs.sphinx-map.ts.net:/volume1/homelab/<folder>`, mounted only while the backup runs | `nfsvers=4.1,soft,timeo=150,retrans=3` |

## Compose projects

Rolled out by Buckle, one module each. The versions are in the compose files.

| Project | Module | NAS directory | Containers | Ports |
|---|---|---|---|---|
| `media` | [nas-media](https://github.com/SpechtLabs/homelab/tree/main/modules/nas-media) | `/volume1/docker/media` | `jellyfin` (host network), `sleeve`, `navidrome`, `needle`, `lathe`, `audiomuse`, `audiomuse-worker`, `audiomuse-db` | 8096; 1900, 7359 discovery; on 127.0.0.1 only: 8337 (sleeve), 4533 (Navidrome), 4534 (needle), 8338 (lathe), 8000 (AudioMuse) |
| `o11y` | [nas-exporters](https://github.com/SpechtLabs/homelab/tree/main/modules/nas-exporters) | `/volume1/docker/o11y` | `NodeExporter`, `SNMPExporter`, `cAdvisor`, all host network | 9100, 9116, 8123 |
| `obsidian` | [nas-obsidian](https://github.com/SpechtLabs/homelab/tree/main/modules/nas-obsidian) | `/volume1/docker/obsidian` | `obsidian-livesync` (CouchDB, host network) | 5984 |
| `backup` | [nas-github-backup](https://github.com/SpechtLabs/homelab/tree/main/modules/nas-github-backup) | `/volume1/docker/backup` | `github-backup` (host network), hourly into `/volume1/backup/github-backup` | |

`needle` writes playlists from a description through the AI Gateway. It signs in with its own Ed25519
key, `/volume1/docker/media/needle/gateway-key.pem` (owner 65532, mode 0400). That key is
on the NAS and in its Hyper Backup; Buckle doesn't manage it. After a restore, put it back before the
container starts, or Docker makes an empty directory in its place. If it's lost, make a new one and give the gateway its public
half, under the issuer `needle` in k8s-deployment. While the gateway doesn't answer, needle plays
music as usual and leaves the feature out.

`lathe` downloads from YouTube. Its queue is in `/volume1/docker/media/lathe`, and what sleeve doesn't get
stays in `/volume1/Media/YouTube`. Both folders belong to 1027:100; after a restore, check that before the
container starts, or Docker makes them for root and lathe can't write. Losing the queue only loses the
list of what's already downloaded.

`needle` also lets people share playlists. It remembers who shares what in
`/volume1/docker/media/needle/shares` (owner 65532, mode 0700), where it writes the file `plugin-token` on
its first start. Navidrome's plugin `/volume1/docker/media/navidrome/plugins/needle.ndp`, from the
[release](https://github.com/SpechtLabs/needle-web-player/releases) needle runs, reads and changes the shared
playlists. An admin sets it up by hand in Navidrome: the address `http://needle:8080`, the token, and the people it may
act for. Buckle manages neither the folder nor the plugin. Put both back after a restore. A new plugin file stays off
until an admin switches it on again.

`github-backup` copies, with every branch and tag but no pull requests, issues or releases:

- cedi's own repositories, private ones included, and those of SierraSoftworks and SpechtLabs, all
  without forks
- everything in bio-routing, compute-blade-community and fam-kienzler, and `connorjaydunn/blog`
- everything cedi starred, in `stars/`

To restore one, clone it from `/volume1/backup/github-backup/<owner>/<repo>` and use its
`refs/remotes/origin/*`: only those are updated. The copy's own `main` stays where it was when it was
first cloned.

Nginx Proxy Manager (80, 81, 443) used to be part of `media`; its old data is still in
`/volume1/docker/media/nginx-proxy/`.

Renovate merges image updates, except: Postgres majors (off, they can't read the old data) and
Jellyfin and CouchDB minors and majors (they convert their data, so they wait for a tick on the
Dependency Dashboard).

### Secrets

Buckle secrets, sent only to a node with `tag:nas`:

| File on the NAS | Holds |
|---|---|
| `/volume1/docker/media/.env` | sleeve's AcoustID and Jellyfin keys, its AudioMuse token and its tsidp client, AudioMuse's database password |
| `/volume1/docker/backup/github-backup/config.yaml` | the GitHub token (`GITHUB_BACKUP_TOKEN`) in every entry |

CouchDB's accounts and cookie secret are
in `/volume1/docker/obsidian/data/etc/local.d/docker.ini`, which CouchDB writes and Buckle leaves
alone.

node-exporter runs with `--collector.disable-defaults` plus `stat`, `time`, `cpu`, `loadavg`,
`hwmon`, `meminfo` and `diskstats`. snmp-exporter reads
`/volume1/docker/o11y/snmp-exporter/snmp.yaml`, which comes from
[wozniakpawel/synology-grafana-prometheus-overly-comprehensive-dashboard](https://github.com/wozniakpawel/synology-grafana-prometheus-overly-comprehensive-dashboard).

## DSM settings outside the repo

| Setting | Where in DSM | Value |
|---|---|---|
| SSO through tsidp | Control Panel > Domain/LDAP > SSO Client | redirect URI `https://nas.sphinx-map.ts.net`, no trailing slash; tsidp client `synology` |
| NFS permissions | Control Panel > Shared Folder > Edit > NFS Permissions | `127.0.0.1`, non-privileged ports allowed |
| UPS | Control Panel > Hardware & Power > UPS; stored in `/usr/syno/etc/ups/synoups.conf` | `ups_mode="slave"`, `upsslave_server="192.168.0.118"`: a network UPS client of isa, not of the UPS Tower (since 2026-12-31) |

The UPS file also has `ups_acl="192.168.0.72|192.168.0.62"` (the NUC and Home Assistant). That's
an ACL for a NUT server, which the NAS doesn't run any more.

## The UPS client

DSM's upsmon logs in to isa's upsd as `monuser`, a secondary (`MONITOR ups@192.168.0.118 1 monuser
... slave` in `/etc/ups/upsmon.conf`). It has an empty `SHUTDOWNCMD`: what happens on an event is
up to `/usr/syno/bin/synoups`, which upssched runs, one event at a time behind the lock
`/tmp/synoups.lock`.

| Event | DSM does |
|---|---|
| On battery for 300 s (`ups_wait_time`) | safe mode |
| Battery low, or FSD on isa | safe mode |
| isa's upsd unreachable for 300 s (`NOCOMMWARNTIME`) | safe mode, on mains power too |

Safe mode stops every service and unmounts the volumes. Before entering it, `synoups` reads
`ups.status` once more and does nothing if that says `OL`. `/tmp/ups.safedown` exists while the
NAS is in safe mode; the next `ONLINE` event then reboots it.

!!! warning "Unverified"
    This is what DSM's config and script say (read on 2026-12-31). No power cut or long isa
    outage has been watched on the NAS since the switch.

## Catalog entities

`resource:nas`, `component:synology-dsm` (APIs `nas-nfs`, `synology-dsm-web`,
`synology-dsm-https`, `synology-drive`), `component:jellyfin` (`jellyfin-web`),
`component:sleeve` (`sleeve-web`), `component:navidrome` (`navidrome-web`),
`component:obsidian-livesync`, `component:github-backup`, and in the observability System `component:nas-exporters`
(`nas-node-exporter`). All in [nas/catalog-info.yaml](https://github.com/SpechtLabs/homelab/blob/main/nas/catalog-info.yaml).
