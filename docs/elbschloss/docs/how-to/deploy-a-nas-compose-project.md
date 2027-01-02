# Change a NAS compose project

Use this to change `media`, `o11y`, `obsidian` or `backup` on the NAS, or to add a project. Buckle
rolls them out: a merge to `main` is a deploy.

1. Edit the project's module (paths in [Synology NAS](../reference/nas.md#compose-projects)). Pin
   images to a tag and a digest.
2. Check it, open a PR and merge it:

    ```sh
    mise run validate
    mise run test-nas
    ```

The NAS is the last rollout phase. Buckle writes the files, runs `docker compose up -d`, and checks
that each app answers. Compose recreates only the containers whose settings changed.

!!! warning "Changes on the NAS don't last"
    Every 15 minutes Buckle puts back what differs: a file edited by hand, a container stopped in
    Container Manager. To try something on the NAS, suspend the module in Buckle first
    (host `nas-elbschloss` > the module > Suspend) and resume it afterwards.

## Change a secret

Change the file in `/etc/buckle/secrets/` on isa, then start a rollout of the stable revision in
Buckle. `AUDIOMUSE_DB_PASSWORD` is the exception: Postgres only reads it when it creates the
database, so change it there first.

## Add a project

Copy a small module such as `modules/nas-exporters`: the compose file goes to
`/volume1/docker/<project>`, `nas-compose up` runs it, and a health check proves it answers. Pass
files that are mounted into a container as `file:service`; Compose doesn't notice when they change.

## Check it worked

The rollout finishes in [Buckle](https://buckle.sphinx-map.ts.net), and on the NAS:

```sh
sudo /usr/local/bin/docker ps --format "{{.Names}}|{{.Image}}|{{.Status}}"
```

## If it didn't

- See what Buckle still wants to change:
  `sudo /volume1/@buckle/bin/nas-compose check /volume1/docker/<project>`.
- A container restarts in a loop: `sudo /usr/local/bin/docker logs <name>`. Revert the commit to go
  back. An app that has already converted its data (Jellyfin, CouchDB) needs its data restored too.
- Up on the LAN but not on the tailnet:
  [Re-create the NAS's Tailscale serve config](recreate-the-nas-tailscale-serve-config.md).
