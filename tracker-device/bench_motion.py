"""PC-only ZX910 bench test: find the motion sensor on the shared I2C bus.

The accelerometer rides I2C0 group 1 with the charger (0x6A) and the AW2023 LED
(0x45). The factory firmware drives QuecOpen GPIO 23 high at startup before
probing the sensor, so GPIO23 is the likely sensor power/enable (the analog of
GPIO37 for the AW2023). GPIO40 is the bus power and must also stay high.

This script holds both high, scans 0x08..0x77, and dumps the first 16 registers
of the candidate accelerometer addresses (QMA6100P 0x12/0x13 reg 0x00 == 0x90,
Mir3da 0x26/0x27 reg 0x01 == 0x13).
"""
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
P = machine.Pin
I = machine.I2C

def rd(addr, reg):
    buf = bytearray([0xa5])
    if bus.read(addr, bytearray([reg]), 1, buf, 1, 0) != 0:
        return -1
    return buf[0]

def scan():
    found = []
    for addr in range(0x08, 0x78):
        buf = bytearray([0xa5])
        if bus.read(addr, bytearray([0]), 1, buf, 1, 0) == 0:
            found.append('%02x' % addr)
    return ','.join(found)

def dump(addr):
    return ','.join('%d' % rd(addr, reg) for reg in range(16))
"""


def test_motion(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE or query(
            port, "'ZX910 tracker starting' in open('/usr/main.py').read()") != 'True':
        raise RuntimeError('Expected an installed ZX910 with the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    # GPIO40 gates the shared bus; GPIO23 is the factory's sensor power enable.
    command(port, 'P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'P(P.GPIO23,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        found = query(port, 'scan()')
        print('I2C scan (0x08..0x77, hex):', found or '(none)', flush=True)
        for addr in (0x12, 0x13, 0x26, 0x27):
            print('addr 0x%02x regs 0..15: %s' % (addr, query(port, 'dump(%d)' % addr)),
                  flush=True)
    finally:
        command(port, 'bus.close()')
        # Release only the sensor power; keep GPIO40 (bus power) high or USB drops.
        command(port, 'P(P.GPIO23,P.IN,P.PULL_DISABLE)')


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
            test_motion(port)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if port.readline().startswith(b'[wdt]'):
                print('Probe complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed. Check the USB connection.')


if __name__ == '__main__':
    run()
