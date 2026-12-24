"""Passively monitor the ZX910 app port and log everything with timestamps.

Reads the tracker's app port (where main.py prints its logs: charging, GNSS,
network, heartbeats, reports, errors) WITHOUT interrupting it, and writes each
line — prefixed with a timestamp — to a log file and to stdout.

Start this before power-cycling the device if you want to capture a full boot.
Press Ctrl+C to stop.

Usage:
    python -B monitor_device.py [--port COM10] [--out device-monitor.log] [--baud 115200]
"""
import argparse
import datetime
import sys
import time

import serial
from serial.tools.list_ports import comports


def find_port():
    for p in comports():
        if (p.vid, p.pid) == (0x2c7c, 0x0903) and (p.location or '').endswith('.5'):
            return p.device
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='', help='Override the auto-detected app port (e.g. COM10)')
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--out', default='device-monitor.log')
    args = parser.parse_args()

    port = args.port or find_port()
    if not port:
        print('No ZX910 app port found. Connect the device or pass --port.', file=sys.stderr)
        sys.exit(1)

    print('Monitoring %s @ %d baud -> %s' % (port, args.baud, args.out), flush=True)
    print('Press Ctrl+C to stop.', flush=True)

    try:
        ser = serial.Serial(port, args.baud, timeout=1)
    except Exception as exc:
        print('Could not open %s: %s' % (port, exc), file=sys.stderr)
        sys.exit(1)

    last_out = time.time()
    buf = b''
    with open(args.out, 'a', encoding='utf-8', buffering=1) as log:
        log.write('--- monitor started %s on %s ---\n' % (datetime.datetime.now(), port))
        while True:
            try:
                chunk = ser.read(4096)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                print('[monitor] read error: %s' % exc, flush=True)
                time.sleep(1)
                continue
            if chunk:
                last_out = time.time()
                buf += chunk
                while b'\n' in buf:
                    raw, buf = buf.split(b'\n', 1)
                    line = raw.decode('utf-8', 'replace').rstrip('\r')
                    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    out = '%s  %s\n' % (ts, line)
                    log.write(out)
                    sys.stdout.write(out)
                    sys.stdout.flush()
            elif time.time() - last_out > 300:
                # Device silent for 5 minutes: confirm the monitor is still alive.
                last_out = time.time()
                note = '%s  [monitor] no device output for 5 min (still listening)\n' % (
                    datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                log.write(note)
                sys.stdout.write(note)
                sys.stdout.flush()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nMonitor stopped.', flush=True)
