"""PC-only ZX910 bench test. Run the LED code in RAM over the USB REPL."""
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
P = machine.Pin
I = machine.I2C
def rd(reg):
    buf = bytearray([165])
    if bus.read(0x45, bytearray([reg]), 1, buf, 1, 0) != 0:
        return -1
    return buf[0]

def wr(reg, val):
    if bus.write(0x45, bytearray([reg]), 1, bytearray([val]), 1) != 0:
        raise ValueError('LED write')

def cycle():
    if rd(0) != 9 or rd(0) != 9:
        raise ValueError('Unexpected ID')
    try:
        wr(0, 0x55)
        utime.sleep_ms(10)
        wr(1, 1)
        utime.sleep_ms(10)
        wr(4, 0)
        for i in range(3):
            wr(0x31+i, 1)
            wr(0x34+i, 96)
        for mask in (1, 2, 4):
            wr(0x30, mask)
            if rd(0x30) != mask:
                raise ValueError('LED readback')
            utime.sleep_ms(2000)
    finally:
        wr(0, 0x55)
"""


def test_led(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE or query(
            port, "'ZX910 tracker starting' in open('/usr/main.py').read()") != 'True':
        raise RuntimeError('Expected an installed ZX910 with the tested QuecPython build.')
    if int(query(port, 'misc.Power.getVbatt()')) < 3650:
        raise RuntimeError('Battery too low for the LED test.')
    command(port, 'exec(' + repr(SETUP) + ')')
    # GPIO40 also gates other peripherals. Dropping it disconnected USB on 0635.
    command(port, 'en=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        command(port, 'extra=P(P.GPIO37,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
        if query(port, 'rd(0)') != '9':
            raise RuntimeError('AW2023 ID did not match. LED writes skipped.')
        print('Start recording now. First color in 5 seconds.', flush=True)
        time.sleep(5)
        for i in range(6):
            print('Cycle', i + 1, 'of 6. Channels 1, 2, 3 for two seconds each.', flush=True)
            command(port, 'cycle()')
    finally:
        command(port, 'extra=P(P.GPIO37,P.IN,P.PULL_DISABLE);bus.close()')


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
            test_led(port)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if port.readline().startswith(b'[wdt]'):
                print('LED sequence complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed. Check the USB connection.')


if __name__ == '__main__':
    run()
