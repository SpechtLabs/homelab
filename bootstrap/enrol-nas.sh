#!/usr/bin/env bash
# Installs the Buckle agent on the Synology, where `buckle up` can't: DSM's
# systemd (219) has no `enable --now`, and DSM updates own the system
# partition, so everything lives in /volume1/@buckle. Run it from the repo root
# on a machine with gh; running it again repairs or updates. After that Buckle
# keeps the files itself (modules/nas-agent, modules/buckle).
# How-to: docs/elbschloss/docs/how-to/enrol-the-nas.md
set -euo pipefail
nas=${1:-king@nas.local}
version=$(sed -n 's/^buckle_version: //p' vars/versions.yaml)
asset=buckle-linux-amd64
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

echo "Buckle $version for $nas"
gh release download "v$version" -R SierraSoftworks/buckle -p "$asset" -D "$tmp"
want=$(gh api "repos/SierraSoftworks/buckle/releases/tags/v$version" --jq ".assets[] | select(.name == \"$asset\").digest")
have=sha256:$(shasum -a 256 "$tmp/$asset" | cut -d' ' -f1)
[ -n "$want" ] && [ "$want" = "$have" ] || { echo "checksum mismatch: $have, GitHub says $want" >&2; exit 1; }

cp modules/nas-agent/files/* "$tmp/"
cat > "$tmp/agent.yaml" <<'YAML'
server: http://buckle.sphinx-map.ts.net:7700
host_id: nas-elbschloss
tls: { insecure_plaintext: true }
state_dir: /volume1/@buckle/state
YAML
cat > "$tmp/remote.sh" <<'REMOTE'
set -eu
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
cd "$(dirname "$0")"
tailscale status --json --peers=false | jq -e '.Self.Tags | index("tag:buckle-agent") and index("tag:nas") and index("tag:tsidp-client")' >/dev/null ||
    { echo "the NAS needs tag:buckle-agent, tag:nas and tag:tsidp-client first" >&2; exit 1; }
b=/volume1/@buckle
mkdir -p "$b/bin" "$b/systemd" "$b/state"
chown root:root "$b"; chmod 0700 "$b" "$b/state"
install -o root -g root -m 0755 buckle-linux-amd64 "$b/bin/.buckle.new"; mv "$b/bin/.buckle.new" "$b/bin/buckle"
install -o root -g root -m 0755 install-units "$b/bin/install-units"
install -o root -g root -m 0644 buckle-agent*.service buckle-agent-restart.timer "$b/systemd/"
[ -e "$b/agent.yaml" ] || install -o root -g root -m 0644 agent.yaml "$b/agent.yaml"
"$b/bin/install-units"
systemctl restart buckle-agent.service
sleep 5
systemctl status buckle-agent.service | head -20
REMOTE
# DSM's sshd has no SFTP for scp's default protocol, hence the pipe.
COPYFILE_DISABLE=1 tar -C "$tmp" -cf - . | ssh "$nas" 'rm -rf ~/.buckle-enrol && mkdir -m 700 ~/.buckle-enrol && tar -C ~/.buckle-enrol -xf - 2>/dev/null'
ssh "$nas" 'sudo sh ~/.buckle-enrol/remote.sh; rc=$?; rm -rf ~/.buckle-enrol; exit $rc'
