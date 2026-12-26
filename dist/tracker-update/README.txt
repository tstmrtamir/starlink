ZX910 tracker - application update package
==========================================

This folder updates the application on ONE already-installed ZX910 tracker
over USB.

Two start scripts are included:
- "Update Tracker.bat"           updates application code only. Device
                                  settings (config.py) on the tracker are
                                  preserved.
- "Update Tracker + Config.bat"  updates application code AND replaces the
                                  tracker's settings with
                                  tracker-device\config.py (server URL, SMS
                                  settings, admin password and intervals).
                                  Use only when the device configuration
                                  should be overwritten.
- "Check Tracker Space.bat"      diagnostic only: prints /usr free space and
                                  file sizes on the connected tracker (the
                                  tracker restarts afterwards).
- "Free Tracker Space.bat"       lists stale backup files on the tracker
                                  (*.old, *.ledold, roam_probe.py, gps.rtcm,
                                  updater leftovers), asks for confirmation and
                                  deletes them to free /usr space.
- "Diagnose Tracker.bat"         troubleshooting: prints the tracker's current
                                  output, checks the REPL, lists /usr files and
                                  missing modules, then restarts it and records
                                  the boot output (any Traceback).

Requirements
------------
- Windows PC with Python 3 and the "pyserial" package installed
  (pip install pyserial).
- One previously installed ZX910 running QuecPython
  EG800ZEULAR05A01M04_OCPU_QPY, connected by USB.
- Close other serial tools (QPYcom, terminal programs, etc.) before starting.
- The COM port is detected automatically; connect the tracker before running.

How to run
----------
1. Connect ONE tracker by USB.
2. Double-click "Update Tracker.bat" (code only) or
   "Update Tracker + Config.bat" (code + settings).
3. Keep the USB cable connected until the update finishes.
   - The tool shows "Staging <file>" / "Verified <file>" for each file that
     differs, then the tracker restarts:
         === ZX910 tracker starting ===
         [wdt] enabled 120
   - With a SIM, wait for "GPS report accepted. Installation verified." or
     "Heartbeat accepted. Installation verified..." (or the timeout message
     "Installed. Neither GPS upload nor heartbeat confirmed yet...").
   - Without a SIM, wait for "No SIM. Files verified... Safe to disconnect."

What is inside
--------------
- Update Tracker.bat           update application code, preserve settings
- Update Tracker + Config.bat  update application code and replace settings
- Check Tracker Space.bat      show /usr free space and file sizes (diagnostic)
- Free Tracker Space.bat       delete stale backup files to free /usr space
- Diagnose Tracker.bat         boot/REPL diagnostic for a tracker that will not start
- tracker-device\              application source the updater sends to the tracker
  - update_tracker.py          USB updater (PC side)
  - install_new.py             shared USB helpers used by update_tracker.py
  - check_space.py             storage diagnostic used by Check Tracker Space.bat
  - free_space.py              cleanup script used by Free Tracker Space.bat
  - diagnose.py                script used by Diagnose Tracker.bat
  - config.py                  deployment settings used by "Update Tracker + Config.bat"
  - main.py, httpka.py, battery.py, charging.py, aw2023.py, motion.py,
    led.py, seq.py, store.py, gpsnav.py, orbits.py, gnss.py
                               the tracker application modules

Notes
-----
- tracker-device\config.py contains the deployment server URL, SMS allowlist
  and admin password. Keep this folder private; edit those values before
  sending the folder if a different deployment is needed.
- Do not edit the other files in tracker-device\ unless you intend to change
  the application; they are exactly what gets uploaded to the tracker.
- Before replacing a changed module, a backup of the previous version is
  saved on this PC under:
      tmp\tracker-updates\<IMEI last 4 digits>\<timestamp>\
- If the USB cable is unplugged or the update is interrupted, reconnect the
  same tracker and run the same bat again; it restores interrupted swaps
  automatically.
- If the tool prints "Update not confirmed" or an error, copy the whole
  message from the window before closing it.
- If an update says "Insufficient space for a safe update", run
  "Free Tracker Space.bat" first: it lists stale backup files left on the
  tracker (for example main.py.old, main.py.ledold, config.py.smsold,
  roam_probe.py, gps.rtcm) and deletes them only after you type y. Then run
  the update again. "Check Tracker Space.bat" shows all /usr files and free
  space if you want to look first.
