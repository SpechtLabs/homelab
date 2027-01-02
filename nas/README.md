# Synology NAS

Buckle rolls out what runs on the NAS, like on every other host:

| Module | What |
|---|---|
| [`nas-media`](../modules/nas-media) | Jellyfin, sleeve, Navidrome, needle, lathe, AudioMuse |
| [`nas-exporters`](../modules/nas-exporters) | node-exporter, snmp-exporter, cAdvisor |
| [`nas-obsidian`](../modules/nas-obsidian) | CouchDB for Obsidian LiveSync |
| [`nas-github-backup`](../modules/nas-github-backup) | github-backup |
| [`nas-serve`](../modules/nas-serve) | the Tailscale Services it hosts |
| [`nas-agent`](../modules/nas-agent), [`nas-compose`](../modules/nas-compose) | what the others need on DSM |

DSM itself (shared folders, NFS rules, SSO, packages, Hyper Backup) is configured by hand. How to
run and change the NAS is in the elbschloss docs
([Backstage](https://backstage.k8s.specht-labs.de/docs/default/system/elbschloss/),
[source](../docs/elbschloss/docs/index.md)):

- [Change a NAS compose project](../docs/elbschloss/docs/how-to/deploy-a-nas-compose-project.md)
- [Enrol the NAS in Buckle](../docs/elbschloss/docs/how-to/enrol-the-nas.md)
- [Re-create the NAS's Tailscale serve config](../docs/elbschloss/docs/how-to/recreate-the-nas-tailscale-serve-config.md)
- [Give a new client NFS access](../docs/elbschloss/docs/how-to/give-a-new-client-nfs-access.md)
- [Fix DSM sign-in](../docs/elbschloss/docs/how-to/fix-dsm-sign-in.md)
- [Reference: the NAS](../docs/elbschloss/docs/reference/nas.md)
