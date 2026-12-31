# Change the UniFi config

Use this to change a network, WiFi, the internet failover, the guest portal, a security setting, a
fixed DHCP lease or a local DNS record. They're manifests in
[modules/unifi/files/site](https://github.com/SpechtLabs/homelab/tree/main/modules/unifi/files/site);
Buckle applies them from isa with [unifi-cli](https://github.com/SpechtLabs/unifi-cli).

**Before you start:** the fields a manifest states are enforced. Change one of them in the UniFi
app and isa's next drift pass (every 15 minutes) changes it back. Everything else in UniFi is
yours to change in the app.

!!! warning "The repo is public"
    Write the few fields you need by hand. Don't commit a `unifi export`: it lists every device
    that was ever on the LAN. Leave out passphrases, the guest password and public IP addresses;
    a field that isn't stated keeps its value.

| File | What's in it |
|---|---|
| `networks.yaml` | LAN (DHCP range only) and Guest Network with its VLAN and subnet |
| `wifi.yaml` | Elbschloss and Elbschloss Guest, without the passphrase; automatic channel planning (off) |
| `internet.yaml` | Failover order: Internet 1, LTE Uplink, 5G |
| `guest-portal.yaml` | The guest WiFi's portal |
| `security.yaml` | Intrusion detection, DNS filtering, encrypted DNS, UPnP |
| `traffic-lists.yaml` | Port lists the firewall policies use |
| `content-filter.yaml` | Ad blocking |
| `qos.yaml` | Which app categories go first, and when |
| `devices.yaml` | The access points' WiFi radios (channel, width, power), port names, the UPS Tower's address, the 5G modem |
| `known-clients.yaml` | Fixed DHCP leases |
| `dns.yaml` | Local DNS records |

1. Edit the manifest. A lease goes into `known-clients.yaml`, named by the device's MAC address:

    ```yaml
    ---
    # What it is
    apiVersion: network.unifi.specht-labs.de/v1alpha1
    kind: KnownClient
    metadata:
      name: aa:bb:cc:dd:ee:ff
    spec:
      use_fixedip: true
      fixed_ip: 192.168.0.50
    ```

    A DNS record goes into `dns.yaml`. An `A` and an `AAAA` record for one name are two
    manifests that differ in `type`.

    For anything else, `unifi networks get "Guest Network" -o yaml` (or `wifi`, `internet`,
    `settings`) shows the fields. State the ones you want enforced. A list replaces the whole
    field. A port forward goes into a new file as `kind: PortForward`; add the file to
    `modules/unifi/module.yaml` as well.

2. See what would change, from your machine:

    ```sh
    unifi diff -f modules/unifi/files/site
    ```

    `+` creates an object, `~` changes a field. A typo in a field name is an error.

3. Open a PR and merge it. The rollout applies it on isa. If UniFi refuses the change, the run on
    isa fails and the rollout pauses.

## Add a VLAN with its own WiFi

This takes two PRs, because the WiFi's manifest needs the ID UniFi gives the new network.

1. Add the network to `networks.yaml`, with a VLAN and a subnet nothing else uses:

    ```yaml
    ---
    apiVersion: network.unifi.specht-labs.de/v1alpha1
    kind: Network
    metadata:
      name: IoT
    spec:
      management: GATEWAY
      enabled: true
      vlanId: 20
      internetAccessEnabled: true
      isolationEnabled: true # can't reach the other networks
      cellularBackupEnabled: false
      mdnsForwardingEnabled: true
      zoneId: 82f6a0b9-04d9-4a5c-9541-ad45fa4d6bfe # Internal
      ipv4Configuration:
        autoScaleEnabled: false
        hostIpAddress: 192.168.20.1
        prefixLength: 24
        dhcpConfiguration:
          mode: SERVER
          ipAddressRange: { start: 192.168.20.10, stop: 192.168.20.254 }
          leaseTimeSeconds: 86400
          pingConflictDetectionEnabled: true
    ```

    `unifi diff` shows it as `+ create`. Merge, and wait for the rollout.

2. Create the WiFi once by hand. Its passphrase can't be in this repo, and UniFi doesn't accept a new
   WiFi without one:

    ```sh
    unifi wifi create "Elbschloss IoT" --network IoT --security WPA2_PERSONAL --passphrase-stdin < passphrase.txt
    rm passphrase.txt
    ```

3. Add the WiFi to `wifi.yaml` without the passphrase, and merge. `unifi networks get -o wide` shows
   the network's ID:

    ```yaml
    ---
    apiVersion: network.unifi.specht-labs.de/v1alpha1
    kind: WifiBroadcast
    metadata:
      name: Elbschloss IoT
    spec:
      enabled: true
      broadcastingFrequenciesGHz: [2.4]
      network:
        type: SPECIFIC
        networkId: <the network's ID>
    ```

To put a switch port on the VLAN, look up the port with `unifi ports get Lab-TOR`, then run
`unifi ports set Lab-TOR <port> --network IoT`. No manifest here states a port's VLAN, so it stays
that way.

!!! danger "Not isa's port"
    `unifi ports set` changes the port at once. Moving isa (Lab-TOR port 21) or an uplink off the LAN
    cuts isa off from the console, and Buckle can't undo it.

## Remove a lease or a record

Nothing here deletes anything in UniFi. Remove the manifest, merge, wait for the rollout, then
remove the lease or the record in the UniFi app. In the other order the drift pass puts it back.

## Check it worked

```sh
ssh cedi@isa "bash -c 'sudo unifi-site diff'"
```

`No differences`. The same is the informational health check `unifi/in-sync` on isa's page in
Buckle.

## What isn't managed

- The LAN's own subnet, VLAN and zone, on purpose: a mistake there can cut isa off from the
  console, and then Buckle couldn't undo it.
- How the internet connections come up (type, VLAN, addresses), on purpose: without internet, Buckle
  can't fetch the fix.
- Passphrases and the guest password: change them in the app.
- Firewall policies, and the address list and group `Synology NAS`: they hold or use the NAS's
  public IPv6 address.
- PoE per port: nut-wake switches it to power-cycle a host.

## If it didn't

- `unifi/in-sync` fails and the diff prints an error: isa can't read the console. Start with
  [UPS — isa can't wake hosts after a power cut](respond-to-a-ups-alert.md#ups-wake-broken), which
  uses the same connection and key.
- UniFi keeps refusing a lease: the address is taken. `unifi known-clients get` and `unifi devices
  get` show by whom.
