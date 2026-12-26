"""PC-only USB updater for previously installed ZX910 trackers."""
import argparse
import ast
import base64
import io
import re
import runpy
import sys
import time
import tokenize
from datetime import datetime

import serial
from serial.tools.list_ports import comports

from install_new import ROOT, MODULES, FIRMWARE, command, query, matches, monitor

BACKUPS = ROOT.parent / 'tmp' / 'tracker-updates'
NEW = '.zxnew'
OLD = '.zxold'
PENDING = '.zxpending'
ADDED = '.zxadded'


def package(include_config=False):
    files = {}
    for module in MODULES:
        if module == 'config' and not include_config:
            continue
        name = module + '.py'
        data = (ROOT / name).read_bytes()
        compile(data, name, 'exec')
        files[name] = data
    if include_config:
        cfg = runpy.run_path(str(ROOT / 'config.py'))
        if cfg['DEVICE_ID'] or not cfg['SERVER_URL'].startswith('https://'):
            raise ValueError('Use automatic IMEI and an HTTPS endpoint in config.py')
    return files


def compact(data):
    # Older trackers may not have room to stage the full source. Preserve
    # string literals and only use the result if Python parses it identically.
    src = data.decode('utf-8-sig').replace('\r\n', '\n')
    lines = src.split('\n')
    keep = set()
    for token in tokenize.generate_tokens(io.StringIO(src).readline):
        row, column = token.start
        if token.type == tokenize.STRING:
            # Indent the opening line normally; preserve continuation lines.
            keep.update(range(row, token.end[0]))
        elif token.type == tokenize.COMMENT:
            lines[row-1] = lines[row-1][:column]
    small = '\n'.join(line.rstrip() if i in keep else
                      ' ' * ((len(line) - len(line.lstrip())) // 4) + line.strip()
                      for i, line in enumerate(lines) if i in keep or line.strip()) + '\n'
    try:
        if ast.dump(ast.parse(small)) == ast.dump(ast.parse(src)):
            return small.encode()
    except SyntaxError:
        pass
    return data


def listing(port):
    return set(query(port, "'|'.join(uos.listdir('/usr'))").split('|'))


def read_file(port, name):
    size = int(query(port, "uos.stat('/usr/%s')[6]" % name))
    data = bytearray()
    while len(data) < size:
        command(port, "f=open('/usr/%s','rb');f.seek(%d);block=f.read(1536);f.close()" %
                (name, len(data)))
        for _ in range(3):
            try:
                block = base64.b64decode(query(port, 'ubinascii.b2a_base64(block).decode().strip()'),
                                         validate=True)
            except ValueError:
                continue
            if len(block) == min(1536, size - len(data)):
                data.extend(block)
                break
        else:
            raise RuntimeError('Incomplete readback: ' + name)
    return bytes(data)


def remove(port, name):
    command(port, "uos.remove('/usr/%s')" % name)


def rename(port, source, target):
    command(port, "uos.rename('/usr/%s','/usr/%s')" % (source, target))


def recover(port, files):
    # The marker exists only until every replacement has passed readback.
    names = listing(port)
    pending = PENDING in names
    if pending:
        print('Restoring interrupted update...', flush=True)
    if ADDED in names:
        if pending:
            added = read_file(port, ADDED).decode().split('|')
            for name in added:
                if name and name in names:
                    remove(port, name)
        remove(port, ADDED)
    for name in files:
        if name + OLD in names:
            if pending or name not in names:
                if name in names:
                    remove(port, name)
                rename(port, name + OLD, name)
            else:
                remove(port, name + OLD)
        if name + NEW in names:
            remove(port, name + NEW)
    if pending:
        remove(port, PENDING)


def stage(port, name, data):
    for offset in range(0, len(data), 510):
        chunk = base64.b64encode(data[offset:offset+510]).decode()
        command(port, "f=open('/usr/%s','%s');f.write(ubinascii.a2b_base64('%s'));f.close()" %
                (name + NEW, 'ab' if offset else 'wb', chunk))
    if not matches(port, name + NEW, data):
        raise RuntimeError('Staged readback mismatch: ' + name)


def wifi_config(data, enabled):
    # Edit only the boolean in the tracker's own config, including on legacy units.
    key = b'HEARTBEAT_WIFI_ENABLED'
    value = b'True' if enabled else b'False'
    pattern = rb'(?m)^(HEARTBEAT_WIFI_ENABLED[ \t]*=[ \t]*)(?:True|False)(?=[ \t]*(?:#|\r?$))'
    if re.search(pattern, data):
        result = re.sub(pattern, lambda m: m[1] + value, data)
    else:
        result = data.rstrip(b'\r\n') + b'\n' + key + b' = ' + value + b'\n'
    compile(result, 'config.py', 'exec')
    return result


def update(port, files, suffix='', wifi=None):
    command(port, 'import modem,uos,ubinascii,sim,gc;gc.collect()')
    imei = query(port, 'modem.getDevImei()')
    if not re.fullmatch(r'\d{15}', imei) or not imei.endswith(suffix):
        raise RuntimeError('Unexpected tracker identity')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Unsupported QuecPython firmware')
    print('Tracker ending', imei[-4:], '- checking application files...', flush=True)
    names = listing(port)
    managed = tuple(dict.fromkeys((*files, 'config.py')))
    if 'main.py' not in names and 'main.py' + OLD not in names:
        raise RuntimeError('Expected an installed tracker. For a fresh unit use Install New Tracker.bat.')
    entry = 'main.py' + OLD if 'main.py' + OLD in names and (
        PENDING in names or 'main.py' not in names) else 'main.py'
    original = read_file(port, entry)
    if b'ZX910 tracker starting' not in original or b'ZX910 tracker starting' not in files['main.py']:
        raise RuntimeError('Unrecognized application. Update refused.')
    recover(port, managed)
    names = listing(port)
    added = {n for n in files if n not in names and n + OLD not in names}
    no_sim = query(port, 'sim.getStatus()') == '0'
    if wifi is not None:
        if b'HEARTBEAT_WIFI_ENABLED' not in original:
            raise RuntimeError('Update the application first with Update Tracker.bat.')
        old = {'config.py': read_file(port, 'config.py')}
        new = wifi_config(old['config.py'], wifi)
        changes = {'config.py': new} if new != old['config.py'] else {}
        print('Heartbeat Wi-Fi scanning:', 'ON' if wifi else 'OFF', flush=True)
    else:
        old = {name: original if name == 'main.py' else read_file(port, name)
               for name in files if name in names}
        changes = {n: d for n, d in files.items() if d != old.get(n) and compact(d) != old.get(n)}
        # Install new modules first so code that imports them is staged after.
        changes = {n: changes[n] for n in sorted(changes, key=lambda n: (n not in added, list(files).index(n)))}
    if not changes:
        print('Already up to date. No files written.', flush=True)
        return no_sim
    block, free = map(int, query(port, "'%d %d' % (uos.statvfs('/usr')[0],uos.statvfs('/usr')[3])").split())
    new = added & set(changes)

    def required():
        # Staged copies plus markers: .zxpending (1 block) and .zxadded
        # (1 block, only when new modules are installed).
        return (sum((len(d) + block - 1) // block for d in changes.values())
                + 1 + (1 if new else 0))
    if required() > free and wifi is None:
        changes = {n: compact(d) for n, d in changes.items()}
    if required() > free:
        raise RuntimeError('Insufficient space for a safe update. Original files retained.')
    folder = BACKUPS / imei[-4:] / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True)
    for name in changes:
        if name in old:
            (folder / name).write_bytes(old[name])
    print('Backup:', folder, flush=True)
    try:
        for name, data in changes.items():
            print('Staging', name, flush=True)
            stage(port, name, data)
        if query(port, 'modem.getDevImei()') != imei:
            raise RuntimeError('Device changed during update')
        if new:
            command(port, "f=open('/usr/%s','wb');f.write(%r);f.close()" % (ADDED, '|'.join(sorted(new)).encode()))
        command(port, "f=open('/usr/%s','wb');f.write(b'1');f.close()" % PENDING)
        for name, data in changes.items():
            if name in old:
                rename(port, name, name + OLD)
            rename(port, name + NEW, name)
            if not matches(port, name, data):
                raise RuntimeError('Installed readback mismatch: ' + name)
            print('Verified', name, flush=True)
        remove(port, PENDING)
    except BaseException:
        if query(port, 'modem.getDevImei()') == imei:
            recover(port, managed)
        raise
    recover(port, managed)
    return no_sim


def run(suffix, wifi=None, include_config=False):
    files = package(include_config)
    ports = [p.device for p in comports() if (p.vid, p.pid) == (0x2c7c, 0x0903)
             and (p.location or '').endswith('.5')]
    if len(ports) != 1:
        raise RuntimeError('Connect exactly one ZX910 running QuecPython.')
    with serial.Serial(ports[0], 115200, timeout=.08, write_timeout=4) as port:
        try:
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.write(b'\x03\r\n')
            time.sleep(.5)
            port.reset_input_buffer()
            command(port, '')
            # Never start a long upload with an armed application watchdog.
            if query(port, "globals().get('_wdt') is None") != 'True':
                raise RuntimeError('Watchdog still active. No files changed.')
            no_sim = update(port, files, suffix, wifi)
        finally:
            port.write(b'\x04')
        port.timeout = .4
        monitor(port, no_sim)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--last4', default='', help='Require this IMEI suffix')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--wifi', choices=['on', 'off'], help='Only change heartbeat Wi-Fi scanning')
    group.add_argument('--config', action='store_true', help='Also deploy config.py (replaces device settings)')
    args = parser.parse_args()
    if args.last4 and not re.fullmatch(r'\d{4}', args.last4):
        parser.error('Expected four digits')
    try:
        run(args.last4, None if args.wifi is None else args.wifi == 'on', args.config)
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        print('Update stopped:', exc, file=sys.stderr)
        sys.exit(1)
