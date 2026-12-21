# Tracker server investigation

The user's G51 manual describes the 365GPS app and device settings but does not specify the device-to-server wire protocol. A published Zhongxun/365GPS protocol describes TCP frames, including login, positions and a server-to-device interval command: https://www.scribd.com/document/783478116/365GPS-2G-and-4G-GPS-Tracker-Communication-Protocol-20240702-2024-09-28-18-54-32 . Compatibility with the user's ZX910P has not been established.

The tracker observed on USB on 2026-12-04 had an ID ending in 7644 and was configured for server5.gps.mn:9096 (103.48.116.28). This differs from the earlier device ID ending in 7484. Do not redirect a device until its identity is confirmed; changing the destination interrupts reporting to its current platform.

`probe.py` is a temporary, bounded, read-only TCP byte capture. It does not implement the protocol, acknowledge device packets, decode GPS locations, configure devices, authenticate users, or serve a web app. Its output can contain device IDs and location information and must be treated as private. The user must control access to any captured logs. It is not a production tracker server.

Once the intended tracker is identified, start a short-lived isolated listener on the user's designated server, check reachability, and capture a device login. Compare bytes with the protocol before implementing a parser and acknowledgements. Restore the prior destination after a temporary capture if an operational server is not ready.
