"""PC-only ZX910 bench test: verify the GPIO30 charging-enable hypothesis.

The factory firmware drives GPIO30 (factory GPIO1, module pin 22) HIGH during
charger setup and LOW afterward to enable charging. This script tests whether
driving GPIO30 low alone starts charging, WITHOUT writing any charger registers.

It keeps GPIO40 high (bus/peripheral power), reads the charger ID and registers
(read-only), and samples the reported battery voltage while GPIO30 is held low
for about 30 seconds. A rising voltage indicates charging; a rise that stops at
~10 s suggests the charger needs the factory 10-second watchdog service.

SAFETY: bench only. The charger IC is unidentified (ID 0x37) and the pack has
its own S-8261 protector (4.28 V overcharge). Keep USB power removable and do
not leave GPIO30 low unattended.
"""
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

def snap():
    return [rd(r) for r in range(15)]

def mv():
    return misc.Power.getVbatt()
"""


def test(port):
    command(port, 'import modem,machine,utime,misc')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Expected the tested QuecPython build.')
    if query(port, 'misc.USB().getStatus()') != '1':
        raise RuntimeError('USB not detected. Connect the charging source.')
    if int(query(port, 'misc.Power.getVbatt()')) < 3400:
        raise RuntimeError('Battery too low for a charging test.')
    command(port, 'exec(' + repr(SETUP) + ')')
    # GPIO40 gates the shared I2C bus and must stay high (dropping it
    # disconnected USB on 0635).
    command(port, 'en=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        print('charger REG03 (ID) =', query(port, 'rd(3)'))
        print('snapshot before   =', query(port, 'snap()'))
        print('voltage before    =', query(port, 'mv()'), 'mV')
        command(port, 'charge=P(P.GPIO30,P.OUT,P.PULL_DISABLE,0);utime.sleep_ms(300)')
        print('GPIO30 driven low. Sampling for ~30 s ...', flush=True)
        for i in range(10):
            time.sleep(3)
            print('t=%2ds  mV=%s' % (3 * (i + 1), query(port, 'mv()')), flush=True)
        print('snapshot low      =', query(port, 'snap()'))
    finally:
        command(port, 'charge=P(P.GPIO30,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
        command(port, 'charge=P(P.GPIO30,P.IN,P.PULL_DISABLE)')
        command(port, 'bus.close()')
        print('GPIO30 released. voltage after =', query(port, 'mv()'), 'mV')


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
                print('Charging test complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed.')


if __name__ == '__main__':
    run()
