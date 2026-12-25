# ZX910 device-to-server JSON reference

This guide covers the QuecPython application in [tracker-device/main.py](../tracker-device/main.py). The fleet uses one HTTPS endpoint for four message types. Each request is a **POST** with `Content-Type: application/json` and **one JSON object** as its body.

**Only GPS reports create route points.** A heartbeat may carry an old position and a boot counter. Check `hb` first so the same heartbeat never creates a route point or restart.

[Open the 14 sample payloads](tracker-payloads.json). Each named entry is an independent example generated using the firmware with simulated hardware. Send only the value of one entry when testing a receiver. The example names and outer container never travel over the wire.

## Route incoming requests

Check in this order, then validate the fields for the selected type. All four carry `id` and `ts`. JSON key order has no meaning.

| Order | Message | How to recognize it | Server action |
|---|---|---|---|
| 1 | [Heartbeat](#heartbeat) | `hb` equals 1 | Update last contact, battery, network and Wi-Fi observations. |
| 2 | [GPS](#gps-position) | `sq`, top-level `la` and `lo`, and `fx` from 1 to 5 | Validate coordinates, deduplicate and add a position. |
| 3 | [Restart](#restart) | `rs` and `sv` without `hb` | Record boot and SIM metadata. |
| 4 | [SMS](#sms) | `ph` and `tx` | Record an incoming message or command for audit. |

Treat unknown or contradictory shapes as invalid. For example, a message with `hb: 1` and top-level GPS coordinates should never fall through to GPS handling. The tracker sends no universal `type` or `ev` field.

## Shared fields

| Key | JSON type | Where | Meaning |
|---|---|---|---|
| `id` | string | All | Device ID. The installer uses the modem IMEI. Preserve leading zeros. Quarantine the fallback `zx910-unknown` rather than merging unrelated devices. |
| `ts` | string or null | All | UTC at payload creation, in `YYYYMMDDHHMMSS`. For example, `20261222061500` means 2026-12-22 at 06:15:00 UTC. Null before clock synchronization. Store server receipt time separately. |
| `bt` | integer | GPS, heartbeat, restart | Estimated battery percent, 0–100. Uses a simplified ZX910 voltage curve from 3.40 to 4.20 V. GPS reports use the same sample for `bt` and `bv` before rounding. A failed voltage read can also yield 0. |
| `cs` | integer or null | GPS, heartbeat | Cellular signal reading from the modem, normally 0–31. Preserve unknown values. GPS uses null on a read exception. A heartbeat can be skipped if the query raises. |
| `ro` | integer | GPS, heartbeat, restart | 1 for roaming, 0 for home or undetermined. Registration takes precedence over the network-code comparison. |
| `mc` | string | GPS, heartbeat, restart | Serving mobile country code, e.g. `"428"` or `"460"`. May be empty. |
| `mn` | string | GPS, heartbeat, restart | Serving mobile network code, e.g. `"07"`. Keep as text. May be empty. |
| `rs` | integer | Restart, shared-URL heartbeat | Persistent boot count, 1–9999, wrapping to 1. A heartbeat reads the current value without incrementing it. It can read 0 if unavailable. |

The serving network can change near a border. Use GPS for physical location. The firmware sends no separate border-crossing or roaming-change message.

## Heartbeat

The heartbeat target is **300 seconds** while online. If a heartbeat becomes due during GPS acquisition, the tracker finishes the search and handles any accepted GPS report first. It then attempts one heartbeat, even if the search timed out. The next interval starts at that attempt. GPS uploads do not reset the timer. Allow for acquisition and network delays when judging whether a device is offline.

```json
{
  "id": "000000000000001", "ts": "20261222061500", "hb": 1, "fx": 0,
  "bt": 75, "ch": 1, "cs": 27, "ro": 1, "mc": "428", "mn": "88", "rs": 7,
  "st": true, "lf": {"la": 47.5, "lo": 106.25, "ag": 180},
  "wf": [
    "02:00:00:00:00:01;-38", "02:00:00:00:00:02;-46",
    "02:00:00:00:00:03;-54", "02:00:00:00:00:04;-62",
    "02:00:00:00:00:05;-70"
  ]
}
```

| Key or variation | How to interpret it |
|---|---|
| `hb` = 1, `fx` = 0 | This is a status message with no live position. It does not establish that the receiver has lost GPS. |
| `ch` integer | USB power at heartbeat time. 1 = plugged in, 0 = disconnected, −1 = unknown. Treat a missing field on older trackers as unknown. USB power can remain present when the battery is full. It cannot confirm active charging. |
| `st` = true | The software has observed at least three quiet readings and there is no pending departure. |
| `st: false` | Movement, uncertain motion, startup or lost GPS are all possible. Do not infer driving from this field alone. |
| `lf` object | Last position accepted by the motion filter, even if its upload failed. Nested `la` and `lo` are **numbers** in decimal degrees. `ag` is its age in whole seconds when the heartbeat was built. |
| `lf: null` | No accepted fix this boot or the age is unknown. Retain any older valid server position with its original time. |
| `wf` with 1–5 strings | Distinct BSSIDs, strongest first. Split each string once at `;`. Keep the upper-case MAC address and parse the second part as a signed RSSI integer from −127 to −1 dBm. A duplicate address keeps its strongest reading. No network names are sent. |
| `wf: []` | A completed scan produced no usable access points. |
| `wf` absent | Scan disabled, unsupported, skipped, failed, or the heartbeat URL is not HTTPS. This is different from a successful empty scan. |
| `rs` absent | A separate heartbeat URL is configured. On the fleet's shared endpoint `rs` is included. |

In the example, the last fix was accepted around **06:12 UTC**. The heartbeat arrived with a timestamp of **06:15 UTC**. Creating a 06:15 route point from `lf` would produce a false location observation.

The PC configuration sets `HEARTBEAT_URL = SERVER_URL`. An empty or missing heartbeat URL disables heartbeats and their Wi-Fi scans. Older configurations may use `STATIONARY_WIFI_ENABLED` as the fallback switch for `HEARTBEAT_WIFI_ENABLED`.

## GPS position

```json
{
  "id": "000000000000001", "sq": 101, "ts": "20261222060100",
  "la": "47.500000", "lo": "106.250000", "fx": 1, "sa": 9,
  "al": "1280.0", "sp": 24, "cs": 27, "ro": 1, "mc": "428",
  "mn": "88", "bv": "3.90", "bt": 66
}
```

| Key | JSON type | Meaning |
|---|---|---|
| `sq` | integer | GPS sequence, 1–9999, wraps to 1. Blocks of ten are reserved in flash. Reboots can skip numbers without losing reports. |
| `la`, `lo` | strings | Signed latitude and longitude in decimal degrees, six decimals. Parse as finite numbers and check −90…90 and −180…180 respectively. Missing coordinates are filtered before normal reporting. |
| `fx` | integer | GGA quality code. Accepted values are 1, 2, 3, 4 and 5. Preserve the raw code. |
| `sa` | integer | Satellites used for the fix. Defaults require at least 5 and an HDOP greater than 0 and at most 3.5. HDOP itself is not uploaded. |
| `al` | string or null | Altitude in metres with one decimal, or null if unavailable. |
| `sp` | integer | Rounded speed in **knots**. Multiply by 1.852 for km/h. 24 knots is about 44.4 km/h. Zero can also mean missing or rejected speed. |
| `bv` | string | Battery voltage in volts with two decimals. A read failure can yield `"0.00"`. |

**Timing and variations.** The first accepted position can be sent immediately. Driving at 8 knots or above targets 15-second checks. Walking targets 30 seconds. Possible departures get a 10-second follow-up. These are sampling targets, not guaranteed uploads. The motion filter suppresses drift and can hold jumps for confirmation.

At a confirmed stop the tracker checks approximately every 60–120 seconds. A fresh position within 10 m of the reference and below 1 knot can be reported after at least 600 seconds since the previous accepted report. No fix means no GPS POST. Walking, driving, stationary refreshes and replayed positions share this shape. There is no explicit activity label or replay flag.

## Restart

Once each time the application starts, including after an update or a soft restart.

```json
{
  "id": "000000000000001", "rs": 7, "ts": "20261222060000", "bt": 75,
  "im": "460070000000000", "ic": "89000000000000000000",
  "ro": 1, "mc": "428", "mn": "88", "sv": "1.0.1"
}
```

| Key | JSON type | Meaning |
|---|---|---|
| `im` | string | SIM subscriber identifier (IMSI). Empty string on a read exception. |
| `ic` | string | SIM card identifier (ICCID). Empty string on a read exception. |
| `sv` | string | Configured application version. Updating Python files preserves device configuration, so this alone cannot identify the exact code revision. |

The firmware forwards the modem's SIM values directly. Treat empty or invalid identifiers as unknown. A device booting without service can queue this record with a null timestamp and empty network fields. It can arrive long after startup. The message contains no restart reason.

## SMS

Only enabled SMS handling and an allowed sender produce these records. They enter the offline queue first, even when online.

```json
{"id":"000000000000001","ph":"+97600000000","tx":"STATUS","ts":"20261222062000"}
```

| Input | What the receiver sees |
|---|---|
| Status command | `tx` is `"STATUS"`. The status reply goes to the phone by SMS. |
| Reboot command | `tx` is `"REBOOT"` whether the password was valid or invalid. Arguments are stripped. This record does not confirm a restart. |
| Other allowed text | `tx` is the original message, including whitespace. Treat it as untrusted text. |
| SMS disabled or sender outside the allowlist | No JSON report. |

`ph` is the sender string as received, which may retain its country prefix. Normalization is used only for the allowlist check. The server should never execute a command from this audit record.

## Delivery, retries and storage

| Message | If offline or delivery fails | Receiver guidance |
|---|---|---|
| GPS | Queued when possible | Deduplicate on device, valid device time and sequence. Keep older samples in history without moving the live marker backwards. |
| Restart | Queued when possible | Use device, boot count and timestamp together. A delayed restart can predate the current heartbeat. |
| SMS | Always queued first | No unique SMS event ID. Identical texts can be separate messages. |
| Heartbeat | Skipped or dropped | No backfill. Track last receipt separately from last known GPS position. |

- Return **HTTP 200 or 201** after accepting a record, including a recognized retry. The device checks the response status. No response JSON is required. A 202 or 204 is treated as failure.
- The persistent queue holds at most 500 entries across all queued types, potentially fewer if flash fills. A full queue refuses new entries. The current flush sends up to 20 records in a single POST as a **JSON array**, oldest first. The server must accept the array and process it **atomically** — return 200/201 only if every record is accepted — so the device removes the whole batch on success and retries the whole batch on any error.

The batch body is a JSON array of the individual records, e.g. `[{...gps...},{...gps...},{...restart...}]`. A receiver that currently reads one object per POST should first `json.loads` the body, then branch on the parsed type: a `list` is a queued batch (process each element in order, store all or none), while a `dict` is a single live report (process as before). If the receiver rejects the array, the device falls back to sending the live record alone (keeping the backlog queued), so a receiver that has not been updated yet still receives new positions.
- A failed queued item stops that flush. Current reports can still arrive ahead of older queued data. An interrupted acknowledgement can cause duplicate delivery. With null `ts`, avoid deduplicating on sequence alone.
- Keep device and server times separately. When device time is unknown, receipt time is an estimate only. Limit access to device and SIM identifiers, precise locations, Wi-Fi identifiers, phone numbers and message text.

## Scope and source

The tracker downloads GPS assistance with a GET. The offline queue and GPS hint are local files. None creates a fifth JSON message type. The legacy TCP dashboard is a separate protocol.

Implementation references: [payloads, SMS and heartbeat](../tracker-device/main.py), [GPS quality](../tracker-device/gnss.py), [counters](../tracker-device/seq.py), [queue](../tracker-device/store.py), [battery](../tracker-device/battery.py), [configuration template](../tracker-device/config.example.py).
