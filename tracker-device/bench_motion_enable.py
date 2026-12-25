"""PC-only ZX910 bench test: wake the motion sensor (0x26, MiraMEMS DA215S).

The sensor powers on suspended: its X/Y/Z data registers (0x02..0x07) read 0 and
do not change until it is put into measurement mode. This tries a few candidate
control-register writes, reads the register back to confirm it was accepted, and
reports the X/Y/Z data after each so we can find the enable sequence.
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

def data():
    return ','.join('%d' % rd(reg) for reg in range(0x02, 0x08))
"""


def test_enable(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE or query(
            port, "'ZX910 tracker starting' in open('/usr/main.py').read()") != 'True':
        raise RuntimeError('Expected an installed ZX910 with the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    command(port, 'P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'P(P.GPIO23,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        print('data (0x02..0x07) before:', query(port, 'data()'), flush=True)
        # Candidate wake-ups. Each is written, read back, then XYZ is sampled.
        for reg, val in ((0x11, 0x1E), (0x11, 0x00), (0x10, 0x00),
                         (0x12, 0x00), (0x0C, 0x00)):
            command(port, 'wr(%d, %d);utime.sleep_ms(200)' % (reg, val))
            rb = query(port, 'rd(%d)' % reg)
            print('wr 0x%02X=%d  readback=%s  data=%s' %
                  (reg, val, rb, query(port, 'data()')), flush=True)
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
            test_enable(port)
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
