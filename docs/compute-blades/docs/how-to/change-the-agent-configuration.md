# Change the agent configuration

Use this to change the fan curve, the critical temperature, LED colours, health indicators, button gestures or the power policy, for all four blades.

**Before you start:** the config on the blades (`/etc/compute-blade-agent/config.yaml`) comes from the repo and Buckle overwrites local edits. Every key is documented upstream in the agent's [configuration reference](https://github.com/compute-blade-community/compute-blade-agent/blob/main/docs/reference/configuration.md). The blades roll out in the `fleet` phase with the other labk3s nodes, after `core`; there's no canary phase since 2026-11-29.

To try a fan speed on one blade without a commit, override it with bladectl, and put it back afterwards:

```sh
bladectl --blade blade-pi2 set fan --percent 80    # fixed speed
bladectl --blade blade-pi2 set fan --auto          # back to the curve
```

## Change it for good

1. Edit [`modules/compute-blade-agent/files/config.yaml.j2`](https://github.com/SpechtLabs/homelab/blob/main/modules/compute-blade-agent/files/config.yaml.j2). For example the fan curve:

   ```yaml
   fan_controller:
     steps:
       - { temperature: 45, percent: 40 }
       - { temperature: 55, percent: 80 }
       - { temperature: 60, percent: 100 }
   ```

   Keep `critical_temperature_threshold` in step with the top of the curve (60 today).
2. Validate locally:

   ```sh
   mise run validate
   ```

3. Open a PR. CI dry-plans every host; the blades' plans show the config diff. Merge it.
4. Buckle rolls it out in `fleet`: it writes the file and restarts the agent (handler `restart`; there's no reload), one server blade and one worker blade at a time, because `k3s-server` and `k3s-agent` (`parallel: 1`) count every change on their hosts. The agent restart doesn't drain the node. On each blade the agent's own `metrics`, `agent` (30 s uptime) and `api-certificate` health checks have to pass before that host counts as healthy.

## Check it worked

```sh
bladectl --blade blade-pi2 describe fan
bladectl -A get status
```

The new curve, and every blade `HEALTH OK`. In the Buckle UI the rollout ends `completed`.

## If it didn't

- The rollout paused in `fleet` on a blade: its health check failed. The `core` hosts and any blade that already passed have the new revision. Look at that host's run in the Buckle UI; the agent's log says why it didn't start:

  ```sh
  ssh pi@blade-pi2 journalctl -u compute-blade-agent -n 50 --no-pager
  ```

  Revert the PR to roll back.
- The log warns about a deprecated key: rename it as the warning says; the old name keeps working until upstream removes it.
