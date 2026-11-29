#!/bin/sh
# Managed by Buckle (modules/rpi-kernel). Installs an unpacked
# SpechtLabs/rpi-kernel release next to the stock kernel:
#
#   rpi-kernel-install DIR      DIR: the release's tarball, unpacked
#
#   DIR/usr/lib/modules/<rel>/  -> /usr/lib/modules/<rel>/ (then depmod)
#   DIR/boot/kernel8-va48.img   -> /boot/firmware/kernel8-va48.img, what
#                                  config.txt's kernel= boots, and
#                                  /boot/vmlinuz-<rel> (base's reboot check
#                                  compares the running kernel with these)
#   DIR/boot/config-<rel>, System.map-<rel> -> /boot/
#
# then removes older -va48 releases, except the running one. Never extracts
# anything into / (/lib is a symlink to usr/lib). Records <rel> in
# /var/lib/rpi-kernel/installed-release.
set -eu
dir=${1:?usage: rpi-kernel-install DIR}
state=/var/lib/rpi-kernel

rel=$(ls "$dir/usr/lib/modules")
[ -n "$rel" ] && [ "$(printf '%s\n' "$rel" | wc -l)" -eq 1 ] || { echo "expected one release in $dir/usr/lib/modules, got: $rel" >&2; exit 1; }
case $rel in *-va48) ;; *) echo "$rel doesn't end in -va48" >&2; exit 1 ;; esac
grep -qx 'CONFIG_ARM64_VA_BITS=48' "$dir/boot/config-$rel" || { echo "$rel isn't built with 48-bit VA" >&2; exit 1; }
[ "$rel" != "$(uname -r)" ] || [ ! -d "/usr/lib/modules/$rel" ] || { echo "$rel is running; not replacing its modules" >&2; exit 1; }

rm -rf "/usr/lib/modules/$rel.new"
cp -R "$dir/usr/lib/modules/$rel" "/usr/lib/modules/$rel.new"
# root-owned whatever the tarball says (a CI build carries its runner's uid).
chown -R root:root "/usr/lib/modules/$rel.new"
rm -rf "/usr/lib/modules/$rel"
mv "/usr/lib/modules/$rel.new" "/usr/lib/modules/$rel"
depmod -a "$rel"

install -m 0644 "$dir/boot/config-$rel" "$dir/boot/System.map-$rel" /boot/
install -m 0644 "$dir/boot/kernel8-va48.img" "/boot/vmlinuz-$rel"
# The firmware partition is FAT: write beside it and rename.
install -m 0755 "$dir/boot/kernel8-va48.img" /boot/firmware/kernel8-va48.img.new
sync
mv /boot/firmware/kernel8-va48.img.new /boot/firmware/kernel8-va48.img
sync

running=$(uname -r)
for old in /usr/lib/modules/*-va48; do
    r=${old##*/}
    [ "$r" = "$rel" ] || [ "$r" = "$running" ] && continue
    rm -rf "$old" "/boot/vmlinuz-$r" "/boot/config-$r" "/boot/System.map-$r"
done

mkdir -p "$state"
echo "$rel" > "$state/installed-release"
echo "installed $rel (running $running)"
