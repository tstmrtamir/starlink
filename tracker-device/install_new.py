"""PC-only installer for fresh ZX910 trackers running the tested QuecPython build."""
import argparse
import base64
import pathlib
import re
import runpy
import time

import serial
from serial.tools.list_ports import comports

ROOT = pathlib.Path(__file__).resolve().parent
MODULES = ('battery', 'charging', 'aw2023', 'motion', 'httpka', 'led', 'seq', 'store', 'gpsnav', 'orbits', 'gnss', 'config', 'main')
FIRMWARE = 'EG800ZEULAR05A01M04_OCPU_QPY'


def package():
    files = {}
    for name in MODULES:
        path = ROOT / (name + '.py')
        data = path.read_bytes()
        compile(data, path.name, 'exec')
        files[path.name] = data
    cfg = runpy.run_path(str(ROOT / 'config.py'))
    if cfg['DEVICE_ID'] or not cfg['SERVER_URL'].startswith('https://'):
        raise ValueError('Use automatic IMEI and an HTTPS endpoint in config.py')
    return files


def command(port, code):
    # Never log REPL echo: it can contain base64-encoded local credentials.
    line = code.encode() + b'\r\n'
    for i in range(0, len(line), 96):
        port.write(line[i:i+96])
        time.sleep(.009)
    end = time.monotonic() + 8
    result = bytearray()
    while time.monotonic() < end:
        result.extend(port.read(4096))
        if result.rstrip().endswith(b'>>>'):
            if b'Traceback' in result:
                raise RuntimeError('Tracker rejected a command')
            return result
    raise RuntimeError('No QuecPython prompt. Use a fresh, powered tracker.')


def query(port, expr):
    reply = command(port, "print('RESULT'," + expr + ")")
    match = re.search(rb'(?m)^RESULT ([^\r\n]*)', reply)
    if not match:
        raise RuntimeError('Missing tracker response')
    return match[1].decode()


def matches(port, name, data):
    path = '/usr/' + name
    if int(query(port, "uos.stat(%r)[6]" % path)) != len(data):
        return False
    for offset in range(0, len(data), 1536):
        expected = base64.b64encode(data[offset:offset+1536]).decode()
        for _ in range(3):
            command(port, "f=open(%r,'rb');f.seek(%d);block=f.read(1536);f.close()" %
                    (path, offset))
            if query(port, 'ubinascii.b2a_base64(block).decode().strip()') == expected:
                break
        else:
            return False
    return True


def install(port, files, suffix):
    port.reset_input_buffer()
    # No Ctrl+C. A tracker already running an application must be left alone.
    command(port, '')
    command(port, 'import modem,uos,ubinascii,sim,net')
    imei = query(port, 'modem.getDevImei()')
    if not re.fullmatch(r'\d{15}', imei) or not imei.endswith(suffix):
        raise RuntimeError('Unexpected tracker identity')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Different firmware build. No installation attempted.')
    print('Tracker ending', imei[-4:], 'SIM state', query(port, 'sim.getStatus()'), flush=True)
    names = set(query(port, "'|'.join(uos.listdir('/usr'))").split('|')) - {''}
    allowed = {'system_config.json'} | set(files) | {n + '.install' for n in files}
    if 'main.py' in names or names - allowed:
        raise RuntimeError('Tracker already provisioned or contains other files. No changes made.')
    # Resume interrupted installs only if completed modules match this package.
    for name in files.keys() & names:
        if not matches(port, name, files[name]):
            raise RuntimeError('Existing module differs: ' + name)
    block, free = map(int, query(port, "'%d %d' % (uos.statvfs('/usr')[0],uos.statvfs('/usr')[3])").split())
    needed = sum((len(d)+block-1)//block for n,d in files.items() if n not in names)
    if free < needed + 4:
        raise RuntimeError('Insufficient device storage')
    # Publish main.py last so a power loss cannot boot a partial application.
    for name, data in files.items():
        if name in names:
            continue
        temp = name + '.install'
        if query(port, 'modem.getDevImei()') != imei:
            raise RuntimeError('Device changed during installation')
        for i in range(0, len(data), 510):
            chunk = base64.b64encode(data[i:i+510]).decode()
            command(port, "f=open('/usr/%s','%s');f.write(ubinascii.a2b_base64('%s'));f.close()" %
                    (temp, 'ab' if i else 'wb', chunk))
        if not matches(port, temp, data):
            raise RuntimeError('Readback mismatch: ' + name)
        command(port, "uos.rename('/usr/%s','/usr/%s')" % (temp, name))
        print('Verified', name, len(data), flush=True)
    print('Free blocks:', query(port, "uos.statvfs('/usr')[3]"), flush=True)
    # A SIM may have finished initializing during the upload.
    no_sim = query(port, 'sim.getStatus()') == '0'
    port.write(b'\x04')
    return no_sim


def monitor(port, no_sim=False):
    deadline = time.monotonic() + (15 if no_sim else 380)
    started = False
    while time.monotonic() < deadline:
        line = port.readline().decode(errors='replace').strip()
        if line.startswith(('[wdt]', '[net] ready=', '[net] roaming=', '[http] status=',
                            '[http] upload failed:', '[charge]', '[gnss] fix=',
                            '=== ZX', '[main] restart event')):
            print(line, flush=True)
        if line.startswith('=== ZX910 tracker starting ==='):
            started = True
        if no_sim and started and line.startswith('[wdt]'):
            print('No SIM. Files verified and tracker restarted. Safe to disconnect.', flush=True)
            return
        if line.startswith('[main] reported'):
            print('GPS report accepted. Installation verified.', flush=True)
            return
        if line.startswith('[heartbeat] sent=True'):
            print(line, flush=True)
            print('Heartbeat accepted. Installation verified. GPS reception still unconfirmed.')
            return
        if line.startswith(('Traceback', '[main] unexpected')):
            raise RuntimeError('Tracker boot error')
    if no_sim:
        raise RuntimeError('Files verified, but tracker startup was not confirmed.')
    print('Installed. Neither GPS upload nor heartbeat confirmed yet. Tracker continues running.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--last4', default='', help='Require this IMEI suffix')
    args = parser.parse_args()
    if args.last4 and not re.fullmatch(r'\d{4}', args.last4):
        parser.error('Expected four digits')
    candidates = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
                  and (p.location or '').endswith('.5')]
    if len(candidates) != 1:
        parser.error('Connect one QuecPython ZX910 at a time')
    files = package()
    with serial.Serial(candidates[0], 115200, timeout=.08, write_timeout=4) as port:
        no_sim = install(port, files, args.last4)
        port.timeout = .4
        monitor(port, no_sim)
