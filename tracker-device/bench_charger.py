"""PC-only, RAM-only qualification check on the known 0635 bench tracker."""
from pathlib import Path
import re
import time

from install_new import FIRMWARE, command, query, serial, comports


def check(virtual=False):
    ports = [p for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)]
    app, = [p for p in ports if (p.location or '').endswith('.5')]
    at, = [p for p in ports if 'USB AT' in p.description]
    if app.location.split(':')[0] != at.location.split(':')[0]:
        raise RuntimeError('Different USB devices')
    with serial.Serial(at.device, 115200, timeout=.6, write_timeout=2) as s:
        s.write(b'ATI\r\n')
        if FIRMWARE.encode() not in s.read(1024):
            raise RuntimeError('Expected QuecPython')
        s.write(b'AT+GSN\r\n')
        if not re.search(rb'\b\d{11}0635\b', s.read(1024)):
            raise RuntimeError('Expected bench device 0635')
    source = Path(__file__).with_name('charger.py').read_text(encoding='ascii')
    if virtual:
        source += '\n' + Path(__file__).with_name('virtual_charger.py').read_text(encoding='ascii')
    with serial.Serial(app.device, 115200, timeout=.1, write_timeout=4) as p:
        p.write(b'\x03\r\n')
        time.sleep(.7)
        p.reset_input_buffer()
        command(p, '')
        try:
            command(p, 'import machine,modem,misc,utime')
            if query(p, 'modem.getDevFwVersion()') != FIRMWARE:
                raise RuntimeError('Firmware changed')
            mv = int(query(p, 'misc.Power.getVbatt()'))
            print('0635 module mV', mv)
            if query(p, 'misc.USB().getStatus()') != '1' or not 3500 < mv <= 4100:
                raise RuntimeError('Bench supply precondition failed')
            command(p, '_src=""')
            for i in range(0, len(source), 320):
                command(p, '_src+=' + repr(source[i:i+320]))
            command(p, 'exec(_src);del _src')
            if virtual:
                command(p, '_v=VirtualCharger(utime.ticks_ms,utime.ticks_diff)')
                command(p, '_w=VirtualWorker(lambda:170,lambda:1);_w.virtual=_v')
                command(p, '_thread_id=_w.start()')
                print('Virtual watchdog running in RAM', flush=True)
                try:
                    for _ in range(8):
                        command(p, 'utime.sleep_ms(4000)')
                        if int(query(p, 'misc.Power.getVbatt()')) <= 3500:
                            raise RuntimeError('Low module voltage')
                finally:
                    command(p, '_w.cancel();utime.sleep_ms(600)')
                print('Virtual levels', query(p, '_v.levels'), 'stop', query(p, '_w.cycle.state'))
                print('Tick samples', query(p, '_v.feeds'))
                assert query(p, '_w.done and _v.levels==[1,0,1] and len(_v.feeds)==4') == 'True'
                assert query(p, '_w.cycle.state') == 'source changed'
                return
            # Synthetic vectors only. The live controller has no approved profile.
            for expression, expected in (
                ('pack_limits(4180,4230,500,20)', True),
                ('pack_limits(4180,4231,500,20)', False),
                ('pack_limits(4180,4230,501,20)', False),
                ('pack_limits(4180,4230,500,50)', False),
                ('pack_safe(3700,0,None)', False),
                ('pack_safe(3700,0,-1)', False),
                ('pack_safe(3700,0,451)', False),
                ('pack_safe(4231,0,200)', False),
                ('pack_safe(3700,501,200)', False),
            ):
                if query(p, expression) != str(expected):
                    raise RuntimeError('Battery qualification failed: ' + expression)
            print('Synthetic pack limits passed')
            if query(p, 'ChargeCycle().start(lambda:55,lambda:1)') != 'unsupported controller or pack':
                raise RuntimeError('Synthetic ID should be blocked')
            print('Synthetic 0x37 blocked')
            if min(mv, int(query(p, 'misc.Power.getVbatt()'))) < 3650:
                print('Below 3650 mV bench threshold. Skipped peripheral power and live I2C.')
                return
            command(p, 'P=machine.Pin;I=machine.I2C')
            # Leave GPIO40 at factory level until the soft restart.
            command(p, '_rail=P(P.GPIO40,P.OUT,P.PULL_DISABLE,1);utime.sleep_ms(300)')
            command(p, '_bus=I(I.I2C0,I.STANDARD_MODE,1)')
            try:
                command(p, '_reader=ChargerReader(_bus)')
                if query(p, '_reader.identity() == 0x37 and approved_profile(0x37) is None') != 'True':
                    raise RuntimeError('Expected unqualified 0635 controller')
                # Constrain real ID reads to the previously checked unsupported part.
                command(p, '_id=lambda: 55 if _reader.identity()==55 else 0')
                state = query(p, 'ChargeCycle().start(_id,misc.USB().getStatus)')
                print('Decision', state)
                if state != 'unsupported controller or pack':
                    raise RuntimeError('Unexpected qualification result')
                for sample in range(2):
                    if sample:
                        time.sleep(2)
                    command(p, '_regs=_reader.snapshot()')
                    raw = bytes(map(int, query(p, 'list(_regs)').strip('[]').split(',')))
                    print('REG00-0E', raw.hex(' ').upper())
                    if len(raw) != 15 or raw[3] != 0x37:
                        raise RuntimeError('Unexpected controller')
            finally:
                command(p, '_bus.close()')
        finally:
            p.write(b'\x04')
            end = time.monotonic() + 20
            while time.monotonic() < end:
                if p.readline().startswith(b'[wdt]'):
                    print('Tracker startup confirmed')
                    break
            else:
                raise RuntimeError('Startup unconfirmed')


if __name__ == '__main__':
    import sys
    check('--virtual' in sys.argv)
