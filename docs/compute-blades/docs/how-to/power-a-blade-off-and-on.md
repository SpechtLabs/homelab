# Power a blade off and on

Use this when a blade has to go off (to pull it, move it, or because it hangs) and come back afterwards.

**Before you start:** a blade is a labk3s node. blade-pi1 and blade-pi2 are k3s servers and etcd members, blade-pi3 and blade-pi4 workers. etcd keeps quorum with two of its three members (clusterpi-leader, blade-pi1, blade-pi2): one server off is fine, two at once stop the cluster's API. So never power off a server blade while another server is down. You need [kubectl access to labk3s](https://backstage.k8s.specht-labs.de/docs/default/system/labk3s/how-to/get-kubectl-access/) (`KUBECONFIG=~/.kube/configs/labk3s`, always `--context labk3s`). bladectl has no power command; you shut a blade down over SSH or with its edge button.

## Drain it first

1. For a server blade, check that the other two servers are up:

   ```sh
   export KUBECONFIG=~/.kube/configs/labk3s
   kubectl --context labk3s get nodes clusterpi-leader blade-pi1 blade-pi2
   ```

   The two you keep must be `Ready`. If one isn't, don't take this blade down.
2. Cordon and drain the blade:

   ```sh
   kubectl --context labk3s drain blade-pi3 --ignore-daemonsets --delete-emptydir-data --timeout=10m
   ```

   You should see `node/blade-pi3 drained`. A blade that hangs can't be drained; power it off anyway.

## Shut it down cleanly

Over SSH:

```sh
ssh pi@blade-pi3 sudo poweroff
```

Or at the rack: **hold the edge button for 5 s**. The edge LED blinks white after 1 s; at 5 s the agent shuts the blade down cleanly (gesture `long_press`, action `shutdown`).

## Power it off at once

For a blade whose shutdown hangs: **press the edge button 5 times quickly** (gesture `multi_press`, action `emergency-poweroff`). The agent powers off without unmounting, after flushing for up to 2 s. Expect a filesystem check on the next boot.

If the agent itself is gone and nothing reacts, remove the blade's PoE power at the switch.

## Power it on again

A blade that's off stays off until its PoE port is power-cycled: a halted blade keeps drawing about 3 W of PoE, and the comment on the `emergency-poweroff` gesture in [`config.yaml.j2`](https://github.com/SpechtLabs/homelab/blob/main/modules/compute-blade-agent/files/config.yaml.j2) says the same. The blades are on the Lab-TOR switch's ports 1–4, and `nut-wake` on isa power-cycles a host's port through [unifi-cli](https://github.com/SpechtLabs/unifi-cli) (Elbschloss docs, [UPS and NUT](https://backstage.k8s.specht-labs.de/docs/default/system/elbschloss/reference/ups-and-nut/)):

```sh
ssh cedi@isa "bash -c 'sudo nut-wake --config /etc/nut-wake/hosts.json --wake blade-pi3'"
```

Tested on blade-pi1: back 40 s after the cycle on 2026-11-28, and on 2026-11-30 through unifi-cli answering ping after 30 s, SSH after 37 s and Ready in Kubernetes about a minute after the cycle. `nut-wake` refuses a host it sees as up (switch port linked up, or answering ping). Unplugging the blade's Ethernet cable and plugging it back in cuts its PoE power just as well.

## Hand the node back

```sh
kubectl --context labk3s get node blade-pi3 -w
```

`Ready,SchedulingDisabled` means k3s is back. Then:

```sh
kubectl --context labk3s uncordon blade-pi3
```

For a server blade, check that its etcd member is back too (the `k3s-server/etcd` health check runs the same):

```sh
ssh pi@blade-pi1 "bash -c 'sudo k3s kubectl get --raw /readyz/etcd'"
```

It prints `ok`.

## Check it worked

1. The blade answers again (a minute or two after power):

   ```sh
   ssh pi@blade-pi3 uptime
   bladectl --blade blade-pi3 get status
   ```

   `HEALTH OK` and `POWER STATUS poe+`.
2. The agent found its smart fan unit (a few thousand RPM, not ~800,000):

   ```sh
   bladectl --blade blade-pi3 get fan
   ```

   If not: [Fix a fan reading of 800k RPM](fix-a-fan-reading-of-800k-rpm.md).
3. `kubectl --context labk3s get nodes` shows the blade `Ready` without `SchedulingDisabled`.
4. In the Buckle UI the host is connected and healthy again, and on the Compute Blade dashboard **Blades online** is back to 4.

Every button press shows as a `button_press` and `button_gesture` event (`bladectl -A events`), so you can see from the Mac what the blade registered.
