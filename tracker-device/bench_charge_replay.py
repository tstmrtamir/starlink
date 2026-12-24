"""PC-only ZX910 bench test: replay the factory charging sequence (supervised).

The factory charge task does 15 charger-register writes, then drives GPIO30
(factory GPIO1, module pin 22) LOW to enable charging. The earlier read-only
test showed GPIO30-low alone does not charge. This script replays the EXACT
factory write sequence extracted from the disassembly audit and samples the
battery voltage to see whether charging starts.

SAFETY: bench only. This WRITES to an unidentified charger IC (ID 0x37). The
pack has an S-8261 protector (4.28 V overcharge), and this script auto-disables
if the reported voltage exceeds 4.25 V. Keep USB power removable and supervise
the whole run.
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

def wr(reg, val):
    # QuecPython I2C.write has no delay argument (unlike read): 5 args only.
    if bus.write(0x6a, bytearray([reg]), 1, bytearray([val]), 1) != 0:
        raise ValueError('charger write')

def snap():
    return [rd(r) for r in range(15)]

def mv():
    return misc.Power.getVbatt()

def factory_enable():
    # Exact factory charge-task order, from the disassembly audit.
    rd(3)                 # read ID (no check)
    charge.write(1)       # GPIO30 high during setup
    charge.write(1)
    rd(4); wr(4, 0x80)    # reset-related write
    rd(6); wr(6, 0x7C)    # safety fields
    rd(6); wr(6, 0x7C)
    rd(1); wr(1, 0x48)
    rd(1); wr(1, 0xC8)    # control bit 7
    rd(1); wr(1, 0xC8)
    rd(2); wr(2, 0xC2)    # voltage setpoint
    rd(2); wr(2, 0xC2)
    rd(2); wr(2, 0xC2)
    rd(5); wr(5, 0x04)    # termination/timer
    rd(3)                 # ID re-check
    rd(1); wr(1, 0x48)
    rd(7); wr(7, 0x00)    # clear bit 3
    rd(4); wr(4, 0x00)
    rd(4); wr(4, 0x00)
    rd(1); wr(1, 0x48)
    charge.write(0)       # GPIO30 low (enable)
    rd(1); wr(1, 0x48)    # control re-assert
    snap()                # read REG00-0E (verification)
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
    command(port, 'en=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
    command(port, 'bus=I(I.I2C0,I.STANDARD_MODE,1)')
    try:
        print('charger REG03 (ID) =', query(port, 'rd(3)'))
        print('snapshot before    =', query(port, 'snap()'))
        print('voltage before     =', query(port, 'mv()'), 'mV')
        command(port, 'charge=P(P.GPIO30,P.OUT,P.PULL_DISABLE,1)')
        command(port, 'factory_enable()')
        print('snapshot after     =', query(port, 'snap()'))
        print('Sampling for ~60 s ...', flush=True)
        for i in range(20):
            time.sleep(3)
            mv = int(query(port, 'mv()'))
            reg0 = query(port, 'rd(0)')
            print('t=%2ds  mV=%d  REG00=%s' % (3 * (i + 1), mv, reg0), flush=True)
            if mv > 4250:
                print('SAFETY: voltage exceeded 4.25 V. Disabling now.', flush=True)
                break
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
            time.sleep(.5)
            port.write(b'\x03\r\n')   # second interrupt (recover_device pattern)
            time.sleep(.5)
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
