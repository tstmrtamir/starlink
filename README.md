# Tracker documentation

[Device-to-server JSON reference](docs/tracker-json.md) · [14 example payloads](docs/tracker-payloads.json)

# Install a new tracker

Use a fresh ZX910 with QuecPython `EG800ZEULAR05A01M04_OCPU_QPY`, Python 3
and pyserial on the PC. This installer does not flash factory firmware.
Review the local `tracker-device/config.py` once before a batch. Leave
`DEVICE_ID` empty to identify each tracker by its own IMEI. The trackers
share the server and SMS settings in this file.

1. Connect one powered tracker at a time and close serial tools.
2. Double-click **Install New Tracker.bat**. To check a particular IMEI
   suffix instead, run `python -B tracker-device/install_new.py --last4 1234`.
3. Keep USB connected through verification and startup. Without a SIM,
   the installer finishes after the startup banner and watchdog status.
   Wait for **Safe to disconnect**. With a SIM, the installer waits for a
   GPS upload or heartbeat. A timeout leaves the application running.
4. Disconnect the finished tracker and repeat for the next unit.

The installer reads back each module before activating it, installs
`main.py` last and refuses devices with an existing `main.py`. If a transfer
stops before activation, reconnect the same tracker and rerun the same
package. Existing completed modules must match.

## Enable or disable Wi-Fi scanning

For new installations, set `HEARTBEAT_WIFI_ENABLED` in `tracker-device/config.py`.
The [low-voltage guard](docs/charger-investigation.md#application-low-voltage-protection)
skips Wi-Fi scans below 3.65 V even when enabled and requests shutdown after
three confirmed readings at or below 3.40 V.
The default is `False`. Use `True` to scan on each HTTPS heartbeat.

For an existing tracker, connect it by USB, close other serial tools and
double-click **Set Tracker WiFi.bat**. Choose **1** to disable scans or
**2** to enable them. The tool backs up the existing configuration locally,
verifies the change and restarts the tracker. Protect the backup because
it contains device settings and may include credentials. The equivalent
command is `python -B tracker-device/update_tracker.py --wifi off` or
`--wifi on`. Ordinary code updates preserve the choice.

Disabling scans omits `wf` and keeps GPS and five-minute heartbeats running.
An absent `wf` can also mean a scan failed.

# Update an installed tracker

Save your changes in `tracker-device`, connect one previously installed
ZX910, close other serial tools and double-click **Update Tracker.bat**.
To require a particular IMEI suffix, use
`python -B tracker-device/update_tracker.py --last4 1234` instead.

The updater pauses tracking and restarts the device even if the files are
already current. It checks the installed versions of `battery.py`, `led.py`,
`seq.py`, `store.py`, `gpsnav.py`, `orbits.py`, `gnss.py` and `main.py`.
It skips `config.py`, diagnostic and PC scripts, and the tracker's data
files. Changes to local settings or new module names are outside this update.

Before replacing changed modules, the updater saves their previous versions
in `tmp/tracker-updates/<IMEI last four>/<timestamp>/` on the PC. It stages
and verifies replacements over USB. If space is limited, it can remove
comments and shorten indentation after checking that the Python syntax tree
is unchanged. Keep the ZX910 startup banner in `main.py` for identification.

Keep USB connected until verification finishes. Without a SIM, wait for
**Safe to disconnect**. With a SIM, look for a GPS upload or heartbeat.
If USB disconnects mid-update, reconnect the same device and rerun the
updater. It recovers interrupted file swaps before comparing files again.
Readback verifies file contents. A later application error or network
timeout does not trigger automatic rollback.

## Automatic recovery from a stalled tracker

Use **Update Tracker.bat** once per installed unit. Look for
`[wdt] enabled 120` after startup. The application feeds QuecPython's
software watchdog during normal progress, including satellite searches,
network registration and idle sleep. If feeding stops for about two minutes,
the module should restart. A USB charge-state change alone does not request
a restart. A deliberate REPL interrupt stops the watchdog for USB updates.

The current code defaults to 120 seconds even on existing installations
with the retired `WATCHDOG_ENABLED = False` setting. Set
`WATCHDOG_TIMEOUT_S = 0` in the device configuration to disable it or
use a value of 120 or greater to change the period. The updater preserves
the configuration on each device. If startup reports `[wdt] unavailable`,
watchdog protection is unconfirmed. A complete electrical lockup may
still require a power cycle.

# GPS tracker configuration

1. Connect and power on the tracker. Close the manufacturer app and other serial tools.
2. Double-click `Open Tracker Config.bat`.
3. Select the tracker serial port. It was COM10 when tested, but Windows can assign a different number.
4. Select **Read settings**. The log shows the device ID, type, timezone, server, location interval, SIM ICCID, and reported APN. The ICCID identifies the SIM card. The interval's units and the meaning of the reported APN value have not been confirmed.
5. To change the server, enter `hostname:port` or `IPv4:port` and select **Set server**. The tool reads it back to verify the device accepted it.
6. To change the location interval, enter a positive whole number such as `600` and select **Set interval**. The tool reads it back. The device's units and valid range have not been confirmed.

The tracker uses 115200 baud, 8 data bits, no parity, and one stop bit. This tool sends the following commands, each followed by a carriage return and line feed:

```
AT+DEVICEID?
AT+DEVICETYPE?
AT+TIMEZONE?
AT+TRACKERSERVER?
AT+LOCATIONINTERVAL?
AT+ICCID?
AT+APN?
AT+TRACKERSERVER=103.48.116.28:9096
AT+LOCATIONINTERVAL=600
```

The commands containing `=` change settings; replace the examples with your own values. The commands ending in `?` read settings. A successful read-back confirms the setting was accepted, but does not establish that the tracker can reach your server or that the server understands its protocol. Recheck after a power cycle to confirm persistence.

If access is denied, close other software using the port. If the tracker does not reply, check its power and port number. The Quectel AT and diagnostic ports serve different purposes; use the tracker's configuration port, not the diagnostic port.

For the device firmware, copy `tracker-device/config.example.py` to `tracker-device/config.py` and configure your server and SMS settings before deployment. The local configuration is excluded from Git.
