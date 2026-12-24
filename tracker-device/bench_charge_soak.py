"""PC-only ZX910 soak test: run the factory charging sequence for a long window.

Confirms the charger (a) keeps charging without the 10-second watchdog service,
and (b) climbs toward ~4.20 V and terminates. Samples Vbatt + REG00 every 30 s
and a full register snapshot every 5 min. Auto-disables if voltage exceeds
4.25 V.

SAFETY: bench only, supervised. Unidentified charger IC (ID 0x37); the pack's
S-8261 protector is the hardware backstop. Keep USB power removable.
"""
import argparse
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
P = machine.Pin
I = machine.I2C

def rd(reg):
    buf = bytearray([165])
    if bus.read(0x6a, bytearray([reg]), 1, buf, 1, 0) != 0:
        return -1
    return buf[0]

def wr(reg, val):
    if bus.write(0x6a, bytearray([reg]), 1, bytearray([val]), 1) != 0:
        raise ValueError('charger write')

def snap():
    return [rd(r) for r in range(15)]

def mv():
    return misc.Power.getVbatt()

def factory_enable():
    rd(3)
    charge.write(1)
    charge.write(1)
    rd(4); wr(4, 0x80)
    rd(6); wr(6, 0x7C)
    rd(6); wr(6, 0x7C)
    rd(1); wr(1, 0x48)
    rd(1); wr(1, 0xC8)
    rd(1); wr(1, 0xC8)
    rd(2); wr(2, 0xC2)
    rd(2); wr(2, 0xC2)
    rd(2); wr(2, 0xC2)
    rd(5); wr(5, 0x04)
    rd(3)
    rd(1); wr(1, 0x48)
    rd(7); wr(7, 0x00)
    rd(4); wr(4, 0x00)
    rd(4); wr(4, 0x00)
    rd(1); wr(1, 0x48)
    charge.write(0)
    rd(1); wr(1, 0x48)
    snap()
"""


def test(port, minutes):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Expected the tested QuecPython build.')
    if query(port, 'misc.USB().getStatus()') != '1':
        raise RuntimeError('USB not detected.')
    if int(query(port, 'misc.Power.getVbatt()')) < 3400:
        raise RuntimeError('Battery too low.')
    command(port, 'exec(' + repr(SETUP) + ')')
    command(port, 'en=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    deadline = time.monotonic() + minutes * 60
    try:
        print('charger REG03 (ID) =', query(port, 'rd(3)'))
        print('snapshot before    =', query(port, 'snap()'))
        print('voltage before     =', query(port, 'mv()'), 'mV')
        command(port, 'charge=P(P.GPIO30,P.OUT,P.PULL_DISABLE,1)')
        command(port, 'factory_enable()')
        print('snapshot after     =', query(port, 'snap()'))
        print('Soaking for %d min (no watchdog service) ...' % minutes, flush=True)
        sample = 0
        while time.monotonic() < deadline:
            time.sleep(30)
            sample += 1
            elapsed = sample * 30
            mv = int(query(port, 'mv()'))
            reg0 = query(port, 'rd(0)')
            print('t=%dm%02ds  mV=%d  REG00=%s' % (
                elapsed // 60, elapsed % 60, mv, reg0), flush=True)
            if sample % 10 == 0:
                print('  snapshot =', query(port, 'snap()'), flush=True)
            if mv > 4250:
                print('SAFETY: voltage exceeded 4.25 V. Disabling now.', flush=True)
                break
    finally:
        command(port, 'charge=P(P.GPIO30,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
        command(port, 'charge=P(P.GPIO30,P.IN,P.PULL_DISABLE)')
        command(port, 'bus.close()')
        print('GPIO30 released. voltage after =', query(port, 'mv()'), 'mV')


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--minutes', type=int, default=20)
    args = parser.parse_args()
    ports = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
             and (p.location or '').endswith('.5')]
    if len(ports) != 1:
        raise RuntimeError('Connect exactly one ZX910.')
    with serial.Serial(ports[0], 115200, timeout=.1, write_timeout=4) as port:
        try:
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.reset_input_buffer()
            command(port, '')
            test(port, args.minutes)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if port.readline().startswith(b'[wdt]'):
                print('Soak test complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed.')


if __name__ == '__main__':
    run()
