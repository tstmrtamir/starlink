"""PC-side: remove stale backup files from the tracker's /usr to free space.

Lists candidate files (old \".*old\" backups such as main.py.ledold,
roam_probe.py, gps.rtcm and updater leftovers), shows their sizes, asks for
confirmation, deletes them and prints the remaining free space. The tracker
restarts afterwards.
"""
import time

import serial
from serial.tools.list_ports import comports

from install_new import command, query

JUNK_NAMES = ('roam_probe.py', 'gps.rtcm')
KEEP = ('main.py', 'gnss.py', 'gpsnav.py', 'orbits.py', 'aw2023.py', 'store.py',
        'seq.py', 'led.py', 'config.py', 'battery.py', 'charging.py', 'motion.py',
        'httpka.py', 'buffer.txt', 'seq.txt', 'system_config.json')


def is_junk(name):
    if name in KEEP:
        return False
    if name in JUNK_NAMES:
        return True
    suffix = name.rsplit('.', 1)[-1]
    return (suffix.endswith('old') or suffix in ('zxnew', 'zxold', 'install')
            or name in ('.zxpending', '.zxadded'))


def main():
    ports = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
             and (p.location or '').endswith('.5')]
    if len(ports) != 1:
        raise SystemExit('Connect exactly one ZX910 running QuecPython.')
    print('Tracker port:', ports[0], flush=True)
    with serial.Serial(ports[0], 115200, timeout=.08, write_timeout=4) as port:
        try:
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.reset_input_buffer()
            command(port, '')
            command(port, 'import uos')
            rows = query(port, "'|'.join(['%s=%d' % (n, uos.stat('/usr/' + n)[6]) "
                           "for n in uos.listdir('/usr')])")
            files = []
            for row in rows.split('|'):
                if '=' in row:
                    name, size = row.rsplit('=', 1)
                    try:
                        files.append((name, int(size)))
                    except ValueError:
                        pass
            junk = sorted([(n, s) for n, s in files if is_junk(n)],
                          key=lambda item: -item[1])
            if not junk:
                print('No stale files found.')
                return
            print('Candidate files to remove:')
            for name, size in junk:
                print('%9d  %s' % (size, name))
            print('%9d  total in %d files' % (sum(s for _, s in junk), len(junk)))
            answer = input('Delete these files from the tracker? [y/N] ').strip().lower()
            if answer not in ('y', 'yes'):
                print('Nothing deleted.')
                return
            for name, _ in junk:
                command(port, 'uos.remove(%r)' % ('/usr/' + name))
                print('removed', name, flush=True)
            print('statvfs(/usr) now:',
                  query(port, "'|'.join([str(x) for x in uos.statvfs('/usr')])"),
                  flush=True)
        finally:
            port.write(b'\x04')
    print('Tracker restarted.')


if __name__ == '__main__':
    main()
