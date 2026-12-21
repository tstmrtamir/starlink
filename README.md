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
