"""PC-side: diagnose a ZX910 tracker that does not start properly.

Captures whatever the tracker is printing, interrupts the app to check the
Python REPL, prints /usr files, missing application modules and free space,
then soft-resets the tracker and records the first seconds of the boot output
(including any Traceback).
"""
import argparse
import time

import serial
from serial.tools.list_ports import comports

from install_new import MODULES, command, query


def missing_modules(names):
    return [m + '.py' for m in MODULES if m + '.py' not in names]


def read_for(port, seconds):
    end = time.monotonic() + seconds
    data = bytearray()
    while time.monotonic() < end:
        chunk = port.read(4096)
        if chunk:
            data.extend(chunk)
    return bytes(data)


def show(label, data):
    print('--- %s ---' % label)
    text = data.decode('utf-8', 'replace').strip()
    print(text if text else '(no output)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='', help='Override port (default: auto-detect)')
    parser.add_argument('--seconds', type=int, default=20, help='Boot capture seconds')
    args = parser.parse_args()
    if args.port:
        ports = [args.port]
    else:
        ports = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
                 and (p.location or '').endswith('.5')]
    if len(ports) != 1:
        raise SystemExit('Connect exactly one ZX910 running QuecPython.')
    print('Tracker port:', ports[0], flush=True)
    with serial.Serial(ports[0], 115200, timeout=.08, write_timeout=4) as port:
        port.reset_input_buffer()
        show('current output (3 s)', read_for(port, 3))
        port.write(b'\x03\r\n')
        time.sleep(.5)
        port.write(b'\x03\r\n')
        time.sleep(.5)
        show('after Ctrl-C (a KeyboardInterrupt Traceback here is normal)',
             read_for(port, 0.5))
        port.reset_input_buffer()
        repl = True
        try:
            command(port, '')
        except Exception as exc:
            repl = False
            print('REPL check failed:', exc)
        print('REPL responding:', repl)
        if repl:
            try:
                command(port, 'import uos,gc')
                names = query(port, "'|'.join(uos.listdir('/usr'))").split('|')
                print('/usr files:', ', '.join(sorted(n for n in names if n)))
                missing = missing_modules(names)
                print('missing app modules:', ', '.join(missing) if missing else 'none')
                if 'main.py' in names:
                    print('main.py size:', query(port, "uos.stat('/usr/main.py')[6]"))
                print('statvfs(/usr):',
                      query(port, "'|'.join([str(x) for x in uos.statvfs('/usr')])"))
                print('free memory:', query(port, 'gc.mem_free()'))
            except Exception as exc:
                print('metadata query failed:', exc)
        port.reset_input_buffer()
        port.write(b'\x04')
        boot = read_for(port, args.seconds)
        show('boot output (%d s after soft reset)' % args.seconds, boot)
        text = boot.decode('utf-8', 'replace')
        if 'Traceback' in text:
            print('>>> RESULT: Traceback in boot output - see above.')
        elif 'ZX910 tracker starting' in text:
            print('>>> RESULT: application started (see output above).')
        else:
            print('>>> RESULT: no startup output captured in %d s.' % args.seconds)
    print('Diagnosis finished.')


if __name__ == '__main__':
    main()
