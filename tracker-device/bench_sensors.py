"""PC-only comparison of supply, ADC0 and ADC1. No charger or GPIO30 writes."""
import argparse
import ast
import re
import time

from install_new import FIRMWARE, command, query, serial, comports

SAMPLE = """
def _sample():
    values = []
    for i in range(8):
        values.append((misc.Power.getVbatt(), _adc.read(misc.ADC.ADC0),
                       _adc.read(misc.ADC.ADC1)))
        utime.sleep_ms(160)
    return values
"""


def measure(port):
    command(port, 'import misc,utime,modem,sys;sys.path.append("/usr");import config,gnss')
    if (query(port, 'modem.getDevFwVersion()') != FIRMWARE or
            query(port, "getattr(config,'CHARGING_ENABLED',False)") != 'False' or
            query(port, "globals().get('_wdt') is None") != 'True'):
        raise RuntimeError('Requires matching firmware, charger off and watchdog inactive')
    command(port, 'exec(' + repr(SAMPLE) + ')')
    command(port, '_adc=misc.ADC()')
    if query(port, '_adc.open()') != '0':
        raise RuntimeError('ADC unavailable')
    try:
        print('GPS    VBAT, ADC0, ADC1 in mV (min, mean, max)')
        for phase in ('off', 'on', 'off', 'on', 'off'):
            if query(port, 'misc.USB().getStatus()') != '1' or not 3650 < int(
                    query(port, 'misc.Power.getVbatt()')) < 4230:
                raise RuntimeError('Outside bench supply range')
            command(port, 'gnss.power_' + phase + '();utime.sleep_ms(500)')
            values = ast.literal_eval(query(port, '_sample()'))
            if len(values) != 8 or any(len(row) != 3 or min(row) < 0 for row in values):
                raise RuntimeError('Invalid ADC sample')
            print(phase, [(min(v), round(sum(v)/len(v), 2), max(v)) for v in zip(*values)], flush=True)
    finally:
        command(port, '_adc.close()')


def run(suffix):
    ports = [p for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)]
    app, = [p for p in ports if (p.location or '').endswith('.5')]
    at, = [p for p in ports if 'USB AT' in p.description]
    if app.location.split(':')[0] != (at.location or '').split(':')[0]:
        raise RuntimeError('USB port mismatch')
    with serial.Serial(at.device, 115200, timeout=.6, write_timeout=2) as s:
        s.write(b'ATI\r\n')
        if FIRMWARE.encode() not in s.read(1024):
            raise RuntimeError('Expected QuecPython')
        s.write(b'AT+GSN\r\n')
        if not re.search(rb'\b\d{11}' + suffix.encode() + rb'\b', s.read(1024)):
            raise RuntimeError('Unexpected tracker')
    with serial.Serial(app.device, 115200, timeout=.1, write_timeout=4) as port:
        for _ in range(45):
            port.write(b'\x03\r\n')
            time.sleep(.8)
            if b'>>>' in port.read(65536):
                break
        else:
            raise RuntimeError('Console unavailable')
        try:
            command(port, 'import modem')
            if query(port, 'modem.getDevImei()[-4:]') != suffix:
                raise RuntimeError('Unexpected tracker')
            measure(port)
        finally:
            port.write(b'\x04')
            end = time.monotonic() + 15
            while time.monotonic() < end:
                if port.readline().startswith(b'[wdt]'):
                    print('Startup confirmed')
                    break
            else:
                print('Startup unconfirmed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suffix', choices=('0635', '2129'))
    run(parser.parse_args().suffix)
