# Enrol the NAS in Buckle

Use this once to put the Synology under Buckle, and again after a DSM reinstall or when the agent
is gone from the NAS. `buckle up` doesn't work there
([why](../explanation/nas-and-tailscale.md#buckle-on-dsm)).

**Before you start:** `ssh king@nas.local`, `gh` signed in, the repo checked out at `main`, and a
recent backup of `/volume1/docker`.

1. Put the secrets on isa, one file each in `/etc/buckle/secrets/` (root, mode 0600):
   `SLEEVE_ACOUSTID_KEY`, `SLEEVE_ACOUSTID_USER_KEY`, `SLEEVE_JELLYFIN_KEY`,
   `SLEEVE_OIDC_CLIENT_ID`, `SLEEVE_OIDC_CLIENT_SECRET`, `SLEEVE_AUDIOMUSE_TOKEN`,
   `AUDIOMUSE_DB_PASSWORD` and `GITHUB_BACKUP_TOKEN`. The values are in the `.env` files and
   github-backup's config on the NAS. `AUDIOMUSE_DB_PASSWORD` has to be the one the database was
   created with.
2. In the Tailscale admin console, give `nas-elbschloss` the tag `tag:buckle-agent`. Keep `tag:nas`
   (its Services) and `tag:tsidp-client` (DSM sign-in).
3. Install the agent:

    ```sh
    bootstrap/enrol-nas.sh
    ```

4. In DSM, open Control Panel > Task Scheduler and create a triggered task: user `root`, event
   Boot-up, command `/volume1/@buckle/bin/install-units`. It puts the agent's units back if a DSM
   update removed them.

## Check it worked

The host `nas-elbschloss` shows up in [Buckle](https://buckle.sphinx-map.ts.net) and converges with
the next rollout. Then, on the NAS:

```sh
sudo /volume1/@buckle/bin/nas-serve check /volume1/@buckle/serve.json && echo ok
sudo /volume1/@buckle/bin/nas-compose check /volume1/docker/media navidrome.toml:navidrome sleeve.yaml:sleeve && echo ok
```

## If it didn't

- `the NAS needs tag:buckle-agent`: step 2, or tailscaled hasn't seen the new tag yet.
- The agent runs but the host doesn't show up: `sudo journalctl -u buckle-agent -n 50`. Without the
  tag, `buckle.sphinx-map.ts.net` doesn't even resolve on the NAS.

## Take it out again

`sudo systemctl disable buckle-agent && sudo systemctl stop buckle-agent`, then forget the host in
Buckle and delete the boot-up task. Containers, files and the serve config stay as they are.
