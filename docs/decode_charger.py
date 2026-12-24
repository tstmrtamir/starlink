"""Offline factory DIAG parser. Print only selected numeric charger messages.
Run python docs/decode_charger.py PATH or --listen for passive USB capture.
"""
import sys
import time
from pathlib import Path
import re


def records(raw, limit=None):
    # OpenCPU text records only. Base ID 0x68007800 plus padded byte count.
    bits = ''.join(map('{:08b}'.format, raw))
    for match in re.finditer('10' + '011010000000000001111000', bits):
        pos = match.start()
        if pos + 34 > len(bits) or (limit is not None and pos >= limit*8):
            break
        size = int(bits[pos+26:pos+34], 2)
        data = bytearray()
        j = pos + 34
        while len(data) < size and j+34 <= len(bits):
            if bits.startswith('1111111111111111', j):
                j = bits.find('0', j) + 1
                if not j or j+34 > len(bits):
                    break
            if bits[j:j+2] != '10':
                break
            data.extend(int(bits[j+2:j+34],2).to_bytes(4,'little'))
            j += 34
        if size and not size % 4 and len(data) == size and 0 in data[-4:]:
            yield bytes(data).split(b'\0')[0].strip()


HEADER = re.compile(rb'^\[(\d+),[^,\]]{1,64},\d+\]\s*(.*)$')
REG = re.compile(rb'\[\d+,fan54015_dump_regs,200\]\s+i\s*=\s*(\d+),\s*data\s*=\s*(?:0x)?([a-fA-F0-9]{1,2})')
OTHER = re.compile(rb'(?:cur_batvol: *\d+ mV|vbat_vol: *\d+ mV|charge state =\d+ \d+|'
                   rb'charge count=\d+|g_batpercentage=\d+|fan5405initvendor_id =\d+|'
                   rb'fan54015_sw_reset|sprdchg_fan54015_(?:start|stop)_charging|cur=\d+|reg_val=\d+)')


class ChargerLog:
    def __init__(self):
        self.rows = self.dumps = 0
        self.pending = []
        self.start = None
        self.last = None

    def consume(self, raw, limit=None):
        for line in records(raw, limit):
            match = HEADER.fullmatch(line)
            if not match:
                continue
            tick, msg = match.groups()
            tick = int(tick)
            if self.last is not None and tick < self.last:
                self.pending.clear()
            self.last = tick
            self.rows += 1
            reg = REG.fullmatch(line)
            if reg:
                idx, val = int(reg[1]), int(reg[2], 16)
                print(tick, 'REG%02X = %02X' % (idx, val), flush=True)
                if idx == 0:
                    self.pending.clear()
                    self.start = tick
                if idx != len(self.pending) or tick - self.start > 5000:
                    self.pending.clear()
                    continue
                self.pending.append(val)
                if len(self.pending) == 15:
                    print('Complete REG00-0E', bytes(self.pending).hex(' ').upper(), flush=True)
                    self.dumps += 1
                    self.pending.clear()
            elif OTHER.fullmatch(msg):
                print(tick, msg.decode(), flush=True)
                if b'start_charging' in msg or b'stop_charging' in msg:
                    self.pending.clear()


def listen(log):
    import serial
    from serial.tools.list_ports import comports
    deadline = time.monotonic() + 120
    print('Waiting for one Quectel DIAG port', flush=True)
    while time.monotonic() < deadline:
        ports = [p.device for p in comports() if (p.vid,p.pid) == (0x2c7c,0x0903)
                 and 'DIAG' in p.description]
        if len(ports) == 1:
            break
        time.sleep(.2)
    else:
        raise RuntimeError('No unique DIAG interface')
    # No serial writes. Capture only in memory, process with overlap.
    raw = bytearray()
    with serial.Serial(ports[0],115200,timeout=.25) as port:
        print('Listening', flush=True)
        end = time.monotonic() + 335
        while time.monotonic() < end and not log.dumps:
            raw.extend(port.read(8192))
            if len(raw) > 65536:
                split = len(raw)-1024
                log.consume(raw[:split+1024], split)
                del raw[:split]
    log.consume(raw)


if __name__ == '__main__':
    log = ChargerLog()
    if sys.argv[1] == '--listen':
        listen(log)
    else:
        with Path(sys.argv[1]).open('rb') as source:
            tail = b''
            while True:
                chunk = source.read(262144)
                if not chunk:
                    log.consume(tail)
                    break
                data = tail + chunk
                split = max(0, len(data)-1024)
                log.consume(data, split)
                tail = data[split:]
    print('App messages:', log.rows, 'complete dumps:', log.dumps)

