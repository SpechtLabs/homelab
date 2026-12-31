#!/bin/sh
# Managed by Buckle (modules/unifi). Compares the manifests in /etc/unifi/site
# with the UniFi site, and applies them.
#
#   unifi-site diff      show the differences (exit: 0 none, 2 some, 1 error)
#   unifi-site check     exit 0 if the site matches the manifests
#   unifi-site drifted   exit 0 only if there are differences; an error isn't one
#   unifi-site apply     apply, only if the diff found differences
set -u

site=${UNIFI_SITE_DIR:-/etc/unifi/site}
key=${UNIFI_SITE_KEY:-/etc/nut-wake/unifi-api-key}

export UNIFI_CONFIG="${UNIFI_CONFIG:-/etc/nut-wake/unifi.yaml}"
export UNIFI_CREDENTIAL_STORE=file
export HOME="${UNIFI_SITE_HOME:-/var/lib/unifi-site}"
UNIFI_API_KEY=$(cat "$key") || exit 1
export UNIFI_API_KEY

# Never the cache: it could hide a change, or show one that's gone.
site_diff() { timeout 60 unifi diff --no-cache -f "$site"; }

case "${1:-}" in
  diff)
    site_diff
    ;;
  check)
    site_diff
    [ $? -eq 0 ]
    ;;
  drifted)
    site_diff
    [ $? -eq 2 ]
    ;;
  apply)
    site_diff
    case $? in
      0) ;;
      2) timeout 120 unifi apply --no-cache --yes -f "$site" ;;
      *) echo "unifi-site: the diff failed, nothing applied" >&2; exit 1 ;;
    esac
    ;;
  *)
    echo "usage: unifi-site diff|check|drifted|apply" >&2
    exit 64
    ;;
esac
