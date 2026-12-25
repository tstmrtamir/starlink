"""PC-only ZX910 bench test: confirm the motion sensor reads motion.

Wakes the DA215S (write 0x11 = 0x1E clears the suspend bit), then samples X/Y/Z
(signed 16-bit little-endian) while still and while you shake it, reporting the
min/max per axis for each window.
"""
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
P = machine.Pin
I = machine.I2C

def rd(reg):
    buf = bytearray([0xa5])
    if bus.read(0x26, bytearray([reg]), 1, buf, 1, 0) != 0:
        return -1
    return buf[0]

def wr(reg, val):
    return bus.write(0x26, bytearray([reg]), 1, bytearray([val]), 1)

def wake():
    wr(0x11, 0x1E)   # clear the suspend bit (power-on default is 0x9E)

def xyz():
    out = []
    for base in (0x02, 0x04, 0x06):
        lo = rd(base)
        hi = rd(base + 1)
        v = lo | (hi << 8)
        if v >= 0x8000:
            v -= 0x10000
        out.append(v)
    return ','.join('%d' % v for v in out)
"""


def sample(port, count, delay):
    values = [[], [], []]
    for _ in range(count):
        parts = [int(x) for x in query(port, 'xyz()').split(',')]
        for i in range(3):
            values[i].append(parts[i])
        time.sleep(delay)
    return [(min(v), max(v)) for v in values]


def test_shake(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE or query(
            port, "'ZX910 tracker starting' in open('/usr/main.py').read()") != 'True':
        raise RuntimeError('Expected an installed ZX910 with the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    command(port, 'P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'P(P.GPIO23,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        command(port, 'wake();utime.sleep_ms(100)')
        print('Stationary (X,Y,Z min..max):', sample(port, 30, 0.1), flush=True)
        print('SHAKE the device now for ~5 seconds ...', flush=True)
        print('Shaking   (X,Y,Z min..max):', sample(port, 50, 0.1), flush=True)
    finally:
        command(port, 'bus.close()')
        command(port, 'P(P.GPIO23,P.IN,P.PULL_DISABLE)')  # keep GPIO40 high


def run():
    ports = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
             and (p.location or '').endswith('.5')]
    if len(ports) != 1:
        raise RuntimeError('Connect exactly one ZX910.')
    with serial.Serial(ports[0], 115200, timeout=.1, write_timeout=4) as port:
        try:
            port.write(b'\x03\r\n')
            time.sleep(.7)
            port.reset_input_buffer()
            command(port, '')
            test_shake(port)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            line = port.readline()
            if line.startswith(b'[wdt]'):
                print('Probe complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed. Check the USB connection.')


if __name__ == '__main__':
    run()

