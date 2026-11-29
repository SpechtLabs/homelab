# Check or roll back the node kernel

Use this when a node misbehaves after a kernel change, or to see which kernel a node runs. The Pi 4 and CM4 nodes boot the 48-bit rebuild of the stock kernel ([The 48-bit kernel](../explanation/kernel-va48.md)); the stock kernel stays installed next to it.

**Before you start:** [kubectl access](get-kubectl-access.md); SSH to the node as `pi`.

## Check

```sh
kubectl --context labk3s get nodes -o custom-columns=NODE:.metadata.name,KERNEL:.status.nodeInfo.kernelVersion
ssh pi@<node> "bash -c 'uname -r; grep CONFIG_ARM64_VA_BITS= /boot/config-\$(uname -r); grep ^kernel= /boot/firmware/config.txt; cat /var/lib/rpi-kernel/installed-release'"
```

A Pi 4 or CM4 node runs a release ending in `-va48`, with `CONFIG_ARM64_VA_BITS=48`, `kernel=kernel8-va48.img` and the same release in `installed-release`. In Buckle its `rpi-kernel/va48` check passes. `clusterpi-leader` runs `-rpi-2712` and has no `kernel=` line.

## Boot the stock kernel once

To compare, or to get a node up whose new kernel has a problem that shows only after boot: `tryboot` boots `tryboot.txt` instead of `config.txt` for exactly one boot, then the next boot goes back to `config.txt`.

1. [Drain the node](drain-and-reboot-a-node.md) and pause it in Buckle, so drift correction doesn't change anything meanwhile.
2. Write a `tryboot.txt` without the `kernel=` line and reboot into it:

    ```sh
    ssh pi@<node> "bash -c 'grep -v ^kernel=kernel8-va48.img /boot/firmware/config.txt | sudo tee /boot/firmware/tryboot.txt >/dev/null; sudo systemctl reboot --reboot-argument=\"0 tryboot\"'"
    ```

3. The node comes back on the stock kernel (`uname -r` ends in `-rpi-v8`). Its `rpi-kernel/va48` check fails, which is expected. The next reboot goes back to the 48-bit kernel; delete `tryboot.txt` when you're done.

The other direction (testing a new 48-bit kernel once, before it's in `config.txt`) is how the first one was tried on `blade-pi4` on 2026-11-29: a `tryboot.txt` with `kernel=kernel8-va48.img` added.

## Roll back for good

If a 48-bit release is broken, pin the previous release: set `rpi_kernel_va48_version` in [`vars/versions.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/versions.yaml) back and push. The rollout installs it and reboots each node, one at a time. Tell Renovate to skip the broken version (close its PR) until a fixed one is out.

To drop the 48-bit kernel altogether, remove `rpi-kernel` from the nodes' selection (its `when:`) and push: Buckle removes the `kernel=` line it owns and the nodes boot stock again at their next reboot. Envoy then stops working on them ([The 48-bit kernel](../explanation/kernel-va48.md)).

## If a node doesn't come back

A kernel that doesn't boot leaves the node off the tailnet. Power-cycle its PoE port (the [fleet docs](https://backstage.k8s.specht-labs.de/docs/default/system/fleet/) have the port map and the UniFi call); if it still hangs, the boot medium needs `config.txt` edited by hand (blades: `rpiboot` over USB, see the compute-blades docs). Without `kernel=` the firmware boots the stock `kernel8.img`.
