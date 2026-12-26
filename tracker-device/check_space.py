"""PC-side: show /usr storage use on the connected ZX910 tracker.

Interrupts the running application briefly, prints the filesystem free space
and every file in /usr (largest first), then soft-resets the tracker so it
resumes normal operation.
"""
import time

import serial
from serial.tools.list_ports import comports

from install_new import command, query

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
        raw = query(port, "'|'.join([str(x) for x in uos.statvfs('/usr')])")
        print('statvfs(/usr):', raw, flush=True)
        values = [int(x) for x in raw.split('|')]
        block = values[0]
        free_blocks = values[3] if len(values) > 3 else 0
        print('block size %d bytes, free %d blocks (~%d bytes)'
              % (block, free_blocks, block * free_blocks), flush=True)
        rows = query(port, "'|'.join(['%s=%d' % (n, uos.stat('/usr/' + n)[6]) "
                       "for n in uos.listdir('/usr')])")
        files = []
        for row in rows.split('|'):
            if '=' in row:
                name, size = row.rsplit('=', 1)
                try:
                    files.append((int(size), name))
                except ValueError:
                    pass
        for size, name in sorted(files, reverse=True):
            print('%9d  %s' % (size, name))
        print('%9d  TOTAL (%d files)' % (sum(s for s, _ in files), len(files)), flush=True)
    finally:
        port.write(b'\x04')
print('Tracker restarted.')
