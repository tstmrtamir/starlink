"""PC-only ZX910 check: confirm a single charger register write is accepted.

The replay failed because I2C.write was called with 6 args; QuecPython
I2C.write takes 5 (no delay) while read takes 6. This script does one no-op
write of the current REG01 value (0x48) and reads it back.
"""
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
P = machine.Pin
I = machine.I2C

def rd(reg):
    buf = bytearray([165])
    rc = bus.read(0x6a, bytearray([reg]), 1, buf, 1, 0)
    return (rc, buf[0])

def wr(reg, val):
    return bus.write(0x6a, bytearray([reg]), 1, bytearray([val]), 1)
"""


def test(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Expected the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    command(port, 'en=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        print('read REG03 (ID)     =', query(port, 'rd(3)'))
        print('read REG01 before   =', query(port, 'rd(1)'))
        print('write REG01=0x48 rc =', query(port, 'wr(1, 0x48)'))
        print('read REG01 after    =', query(port, 'rd(1)'))
    finally:
        command(port, 'bus.close()')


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
            test(port)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if port.readline().startswith(b'[wdt]'):
                print('Debug complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed.')


if __name__ == '__main__':
    run()
