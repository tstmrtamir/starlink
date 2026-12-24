# Tracker Studio development server

See the [device JSON reference](../docs/tracker-json.md) and [example requests](../docs/tracker-payloads.json) for the HTTP receiver.

## QuecPython GPS assistance and heartbeat integration

The HTTP receiver selected by the device's SERVER_URL is separate from the TCP
dashboard below. The device defaults to downloading NOAA broadcast navigation
data over cellular when stationary or searching, at most once per hour after
success and no sooner than ten minutes after a failed direct download. Upload
main.py, orbits.py and gpsnav.py together with the other device modules.
Fresh GPS records are used at the next receiver power-up. The GPS minus UTC
offset in gpsnav.py, orbits.py and gps_assist.py must match (18 s in 2026).

To reduce cellular data and processing, run the following command on a host
with the repository layout intact. Serve the output as a static binary file
over HTTPS and set GPS_ORBITS_URL to that file's URL. The publisher updates
every 15 minutes. Devices poll a configured mirror every 30 minutes after
success. An empty URL disables network refresh.

```sh
python3 tracker-server/gps_assist.py /path/to/public/gps.rtcm --watch
```

The example sets HEARTBEAT_URL to SERVER_URL. The receiver must handle
hb=1 before GPS ingestion. An empty or absent HEARTBEAT_URL disables
status uploads and Wi-Fi scans. HEARTBEAT_INTERVAL_S defaults
to 300 seconds. GPS reports do not reset this timer. While online the
device targets a live status every five minutes, even without a fix.
Heartbeat Wi-Fi and HTTP work waits for the current GPS search to finish
or time out. Several missed intervals produce only one current heartbeat.
An example with synthetic values follows.

```json
{"id":"example","ts":"20261221140000","hb":1,"fx":0,"bt":71,"ch":1,"cs":29,"ro":1,"mc":"428","mn":"88","st":true,"lf":{"la":47.5,"lo":106.25,"ag":300},"wf":["02:00:00:00:00:01;-52"],"rs":93}
```

Heartbeat field `ch` reports USB power (1 connected, 0 disconnected,
−1 or missing unknown). It does not measure charge current.
Other heartbeat keys include `wf` for Wi-Fi, `st` for stationary,
`lf` for the last fix and `lf.ag` for its age in seconds. `fx` stays 0
because the heartbeat carries no live fix.
As on GPS reports, `ro` indicates roaming (1) or home (0) and `mc` and
`mn` are the serving MCC and MNC strings. Preserve leading zeros. Network
changes near a border cannot establish the exact crossing location.
Route hb=1 to device status before GPS ingestion. On the shared endpoint
rs is the current boot counter, unchanged by heartbeats. With
HEARTBEAT_WIFI_ENABLED and HTTPS, each heartbeat can include up to five distinct access point
BSSIDs, strongest RSSI first (dBm). Split each `BSSID;RSSI` string at the
semicolon and parse RSSI as a signed integer. An empty list means no usable signals.
The field is omitted if scanning fails or is skipped. No SSIDs are included.
Restrict access and retention since these identifiers can reveal location.

The timestamp is UTC and may be null before sync. Last fix is null before
acquisition or when age is unknown. Store as status, never as a GPS point.
Display the last valid location with its age, adding elapsed time since this
message. Return HTTP 200 or 201. These events are not replayed after outages.
For regular GPS reports, deduplicate retries by device, UTC timestamp and
sequence together when the timestamp is available. Sequence alone wraps.

The device connects to TCP port 15199. The dashboard backend listens only on 127.0.0.1:18788 and must be published through an HTTPS reverse proxy using the configured hostname. Do not expose the backend directly to the internet. Dashboard users sign in using the password configured with `python3 set_password.py`; that command stores a salted scrypt hash in `password.hash` with private permissions.

The development server accepts only the configured device ID, but this is not cryptographic device authentication. Anyone who knows that ID and can reach the tracker port might impersonate the device. Packet logs can contain sensitive identifiers, location and network details; keep the database and server directory private. This is experimental software.

The implementation was tested locally with observed login, status and cell report packets, and a published example GPS packet. GPS and interval setting remain unverified with the live device. Cell-tower reports are stored as raw packets; they are not converted to coordinates. A server response to the device's settings-synchronization request is intentionally not synthesized because its complete settings are not yet known.

The interval API reports only that a command was sent; it does not claim that the tracker applied it. Verify independently by reading the interval from the device. The tracker parser supports only a subset of possible packet variants and may disconnect on unrecognized frames.

The dashboard also sends the documented Topin commands for starting/stopping the find function and requesting a fresh location. The related protocol says find can activate a speaker; the actual light/sound behavior and support on the ZX910P must be verified physically. A sent command is not proof that the tracker applied it. The server does not currently configure roaming because a compatible network command has not been established.
