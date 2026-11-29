# The 48-bit kernel

Since 2026-11-29 the Pi 4 and CM4 nodes of labk3s (`clusterpi-worker1..4`, `blade-pi1..4`) boot a rebuilt kernel, `6.12.115-1.rpt1-rpi-v8-va48`, instead of Raspberry Pi OS's stock `6.12.115+rpt-rpi-v8`. It is the stock kernel with one change: 48-bit virtual addresses (`CONFIG_ARM64_VA_BITS_48`) instead of 39. `clusterpi-leader`, a Pi 5, keeps its stock `rpi-2712` kernel, which has 47 bits.

## Why

Envoy's allocator, Google's tcmalloc, assumes a 48-bit address space and reserves ranges above what 39 bits allow. On the stock Pi 4 kernel every Envoy aborts at start:

```text
MmapAligned() failed - unable to allocate with tag (hint=0xf9fc0000000, size=1073741824, ...)
Note: the allocation may have failed because TCMalloc assumes a 48-bit virtual address space size
```

Tested on 2026-11-29 with Envoy Gateway's image (`envoyproxy/envoy:distroless-v1.40.2`): it died on `clusterpi-worker1` and `blade-pi3` and ran on `clusterpi-leader`; on `blade-pi4` with the 48-bit kernel it ran. Envoy is what labk3s needs it for twice: Envoy Gateway as the cluster's ingress, and Cilium's L7 proxy (`cilium-envoy`), which HTTP-aware network policies need ([Cilium as the CNI](cilium.md)).

## Where it comes from

[SpechtLabs/rpi-kernel](https://github.com/SpechtLabs/rpi-kernel) builds it on GitHub Actions: Raspberry Pi's own Debian source package (`linux_<version>.dsc` from `archive.raspberrypi.com`, with its patches), the config of their binary package `linux-image-<version>+rpt-rpi-v8`, compiled in `debian:bookworm` with the same gcc-12 they use. The only differences from the stock config are the VA bits and what follows from them (four page-table levels, a wider mmap randomisation range). Each release is a tarball with the kernel image and its modules.

The release name carries the whole Debian version and ends in `-va48` (`6.12.115-1.rpt1-rpi-v8-va48`), so it installs next to the stock kernel and a rebuild of the same upstream version gets its own module directory.

## How it stays current

1. Raspberry Pi publishes a new kernel. Renovate in SpechtLabs/rpi-kernel sees `linux-image-rpi-v8` move in the archive and opens a PR on `kernel-version`; the PR builds the kernel as its check (about 25 minutes) and automerges; `main` releases that build.
2. Renovate in this repo sees the release and bumps `rpi_kernel_va48_version` in [`vars/versions.yaml`](https://github.com/SpechtLabs/homelab/blob/main/vars/versions.yaml); patch and minor bumps automerge.
3. Buckle's rollout runs [`modules/rpi-kernel`](https://github.com/SpechtLabs/homelab/blob/main/modules/rpi-kernel/module.yaml) on each node: download, install next to the running kernel, reboot. The module is `disrupts: node`, so labk3s drains the node first, and `k3s-server`/`k3s-agent`'s `parallel: 1` keep it to one server and one worker at a time.

The stock kernel packages keep updating through the nightly `apt upgrade`; they just aren't booted. `base`'s nightly reboot check compares the running kernel with `/boot/vmlinuz-*` of the same flavour, the part after the last dash: for these nodes `va48`, so a new stock kernel no longer reboots them, and a new va48 one installed outside a rollout does.

## What the module does on a node

| Step | Where |
|---|---|
| Downloads `rpi-kernel-va48.tar.gz`, checked against the release's `.sha256` | `/var/cache/buckle-releases/` |
| Unpacks it beside the system, never into `/` (`/lib` is a symlink to `usr/lib`) | `/var/lib/rpi-kernel/<version>/` |
| `rpi-kernel-install` copies the modules, runs `depmod`, puts the image where the firmware and `base` look, and removes older `-va48` releases except the running one | `/usr/lib/modules/<release>/`, `/boot/firmware/kernel8-va48.img`, `/boot/vmlinuz-<release>`, `/boot/config-<release>` |
| Sets `kernel=kernel8-va48.img` in `config.txt` `[all]`, only after the install | `/boot/firmware/config.txt` |
| Reboots when the kernel or `config.txt` changed | |
| Health check `va48`: the running release is the installed one and has `CONFIG_ARM64_VA_BITS=48` | `/var/lib/rpi-kernel/installed-release` |

No initramfs: the kernel has the SD, eMMC and NVMe drivers and ext4 built in, and mounts the root by `PARTUUID` itself. The device trees and overlays stay the ones `raspi-firmware` installs for the stock kernel of the same version.

A release that is rebuilt under the same tag (a change to the build, not the kernel) doesn't reach nodes that already installed that version: the unpacked tree is kept, and the install compares against it. They get the next version.
