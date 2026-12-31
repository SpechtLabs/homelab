# How power-loss shutdown is ordered

Everything at home hangs off one Ubiquiti UPS Tower with roughly 19 minutes of battery at
today's load. The NUT setup spends that battery on the few hosts that matter during and right
after an outage, turns the rest off early, and lets isa, as the NUT primary, call the end.
Exact values are in [UPS and NUT](../reference/ups-and-nut.md).

## The sequence

```mermaid
sequenceDiagram
  participant U as UPS Tower
  participant I as isa (primary)
  participant E as early hosts
  participant L as jumphost, timepi
  U->>I: OB (proxy polls every 2 s)
  I->>E: ONBATT (clients poll every 5 s)
  I->>L: ONBATT
  Note over E: upssched timer, 60 s
  E->>E: power off (ONLINE in time cancels it)
  Note over I,L: stay up on battery
  U->>I: OB LB
  I->>I: set FSD on its own upsd
  I->>L: FSD
  L->>L: power off at once
  Note over I: wait up to HOSTSYNC 30 s for logouts, FINALDELAY 5 s
  I->>I: shutdown -h
```

The NAS isn't in the diagram because Buckle doesn't configure it, but since 2026-12-31 it hangs
off isa too: DSM's upsmon is a secondary of isa's upsd, over the LAN. DSM goes into safe mode
(it stops its services and unmounts the volumes) at whichever comes first: 5 minutes on battery,
low battery, or isa's FSD. Home Assistant only reads the status.

## Why early and late

The early group is the big one: labk3s's nine nodes (the five clusterpi Pis and, since 2026-11-29, the four blades), three Ceph Pis and the NUC. None
of them is needed to get through an outage or to recover from one, and each drew battery for
nothing, so they go after a minute. A minute rides out a flicker without taking the cluster
down. How Ceph and labk3s come back afterwards is in their own docs.

The late hosts are the ones you want last: the jumphost is the way in, timepi is the LAN's
time source. isa outlasts them because it's the primary: it sets FSD, and upsmon on a primary
waits for its secondaries to log out before it shuts its own host down.

## Why isa is the primary

Until November 2026 nobody was. isa's upsmon was a secondary of the UPS Tower, and every client
a secondary of isa's proxy, so on low battery each host waited `HOSTSYNC` for an FSD that never
came and then shut down on its own clock, isa included. That works, but nothing ordered it,
and isa could go before the hosts reading the UPS through it.

As the primary of the proxied UPS on its own upsd (`ups@localhost`, user `admin`), isa sets the
FSD flag there. upsd adds that flag to `ups.status` itself, so it works on a dummy-ups repeater
even though the UPS Tower never hears about it. Every secondary sees FSD on its next poll.

If the primary fails anyway (isa down, or its upsmon not logged in), the old behaviour is the
fallback: secondaries see `OB LB`, wait 15 s, and shut down themselves. A client whose UPS
disappears while on battery also counts it as critical after `DEADTIME` (30 s). The Buckle
check `nut-server: primary` and the alert `UPS — metrics stale` are there so that state doesn't
last unnoticed.

## Why FSD waits for low battery

isa could force FSD after a fixed time on battery and have everything down long before the
battery is critical. It doesn't, because of kill-power (next section): nothing can tell this
UPS to cut its outlets after the hosts are down. With an early FSD, the halted hosts would sit
on a live UPS for many minutes, and if the mains came back in that time, they'd stay off until
someone cycled their power. Waiting for LB keeps jumphost, timepi and isa up through outages of
around 20 minutes, and drains the battery close to empty, so the outlets drop soon after the
hosts are down and come back with the mains.

The price is that the UPS's own LB threshold decides, and it isn't visible: the UPS exposes no
`battery.charge.low` or `battery.runtime.low`. That's why `UPS — less than 10 minutes of
battery left` pages first, and why `sudo upsmon -c fsd` on isa is the documented way to go
early by hand.

## Why there's no kill-power

NUT's kill-power has the primary write a flag file, and the system's last shutdown step
(`nutshutdown`) runs the driver once more to switch the UPS off after a delay. Through isa's
proxy that can't be trusted:

- the driver is dummy-ups, run at the very end of isa's shutdown, when its network route to the
  UPS Tower may already be gone;
- the UPS Tower has no delayed shutdown. Its instant commands are `load.off`, `load.on`,
  `shutdown.reboot` and `test.battery.start`, with no `ups.delay.shutdown`, so the only way to
  cut the load is at once, which would also cut the NAS in the middle of its own shutdown.

So isa's upsmon has no `POWERDOWNFLAG` and `nutshutdown` does nothing. The consequence is the
classic power race: if the mains return after the hosts have shut down but before the battery
is empty, the outlets never lose power and the hosts that powered off stay off. Waiting for LB
makes that window short. If it happens, cycle their power by hand.

## Waking the early hosts after a short outage

The same race hits the early hosts much more often: any outage longer than their 60 s and
shorter than the battery leaves them halted on live outlets. isa is still up then, so it fixes
it. `nut-wake` notes which hosts are up while the UPS is on mains, takes that list when the UPS
goes on battery, and once the mains have been back for 2 minutes wakes each of them that is
still down.

None of the Pis can wake on LAN, but every early Pi is powered over PoE from Lab-TOR, and a
halted Pi keeps drawing PoE. Cycling its switch port is a power cut to a host that's already
halted, so it boots. The NUC isn't on PoE; it gets a Wake-on-LAN packet, which needs the NUC's
BIOS to allow it.

Cutting power to a running host is the failure to avoid, so a host counts as down only if its
switch port has no link *and* it doesn't answer ping. Hosts that were already off before the
outage aren't touched. The UPS status comes from the UPS Tower directly, not through the proxy.
A host that doesn't come back after two tries, 5 minutes apart, raises an alert instead of
being cycled forever.

A long outage needs none of this: the battery runs flat, the outlets drop, and the switch, the
Pis and the NUC boot when the mains return. isa's BIOS has to power on after AC loss for it to
rejoin. What's left is a short window: the mains returning after isa itself shut down on FSD but
before the battery was empty. Nothing is up to wake anyone then.

## Why a proxy at all

The catalog's reason is that the fifteen clients shouldn't all poll the UPS. The proxy also
gives them one name, `svc:nut`, that can move to another host without touching a client.
Home Assistant stays on the LAN because `tag:smarthome` has no grant to `svc:nut`.

## Why the NAS reads isa, not the UPS

Until 2026-12-31 DSM polled the UPS Tower directly. When the UPS dropped off the network for a
moment on 2026-12-30, one `upsc` that DSM had started hung and never returned. DSM's handler,
`/usr/syno/bin/synoups`, takes a lock and runs one event at a time, so every later event queued
behind it, and a power cut would have too: DSM's upsmon has an empty `SHUTDOWNCMD`, so that
script is its only way to react.

isa's proxy keeps answering while the UPS Tower is briefly away, so the NAS no longer sees those
drops. It costs two things:

- **The NAS depends on isa.** If isa's upsd is gone for 5 minutes (`NOCOMMWARNTIME` 300), DSM goes
  into safe mode, even on mains power. Before longer work on isa, turn off UPS support in DSM.
- **The NAS shares isa's blind spot.** While the proxy serves old values, the NAS doesn't notice a
  power cut either. `UPS — UPS Tower unreachable from isa` is the alert for that.

## Still unverified

!!! warning "No full power cut has happened under this config"
    The NUT journals on isa (10 days) and a Pi (30 days, as of 2026-11-26) show no power
    event. The sequence above is what the config and NUT's documented upsmon behaviour say,
    not something anyone has watched end to end. `nut-wake` was tested by hand on blade-pi1
    (halted, then its port cycled from isa; back in 40 s on 2026-11-28, and in 30 s through
    unifi-cli on 2026-11-30), not yet after a real outage.
