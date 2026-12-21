"""Experimental single-device Topin tracker server and loopback dashboard."""
import argparse
import asyncio
import datetime
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import struct
import urllib.parse
from pathlib import Path

MAX_BUFFER = 8192
END = b'\r\n'
HEADER = b'xx'


def frame(kind, payload=b''):
    return HEADER + bytes([1 + len(payload), kind]) + payload + END


def pop_packet(buffer):
    """Extract the observed incoming frame variants; retain incomplete bytes."""
    while len(buffer) >= 2 and buffer[:2] != HEADER:
        del buffer[0]
    if len(buffer) < 4:
        return None
    size, kind = buffer[2], buffer[3]
    if kind == 1:
        length = 15
    elif kind in (0x30, 0x57):
        length = 6
    elif kind == 0x13:
        length = size + 4
        if len(buffer) < length:
            return None
        if buffer[length - 2:length] != END:
            length += 1
    elif kind in (0x18, 0x19):
        # Observed 4G cell report: time, wifi entries, cell count, MCC/MNC,
        # 9-byte cell entries, alarm and terminator. The size byte is a wifi count.
        count_offset = 10 + size * 7
        if len(buffer) <= count_offset:
            return None
        length = count_offset + 1 + 3 + buffer[count_offset] * 9 + 1 + 2
    elif kind in (0x10, 0x11):
        length = size + 6
    elif kind == 0x49:
        # Some firmware uses length 01 for a reply that still includes a state byte.
        length = 7 if size in (1, 2) else size + 5
    elif kind == 0x80 and size == 2:
        # Observed location acknowledgement has no payload despite length 02.
        if len(buffer) < 6:
            return None
        length = 6 if buffer[4:6] == END else 7
    else:
        length = size + 5
    if length < 6 or length > 2048:
        raise ValueError('invalid packet length')
    if len(buffer) < length:
        return None
    if buffer[length - 2:length] != END:
        raise ValueError('unrecognized packet layout')
    result = bytes(buffer[:length])
    del buffer[:length]
    return result


def decode_gps(payload):
    if len(payload) < 18:
        raise ValueError('short GPS payload')
    year, month, day, hour, minute, second = payload[:6]
    timestamp = datetime.datetime(2000 + year, month, day, hour, minute, second,
                                  tzinfo=datetime.timezone.utc).isoformat()
    latitude = int.from_bytes(payload[7:11], 'big') / 1800000
    longitude = int.from_bytes(payload[11:15], 'big') / 1800000
    flags = int.from_bytes(payload[16:18], 'big')
    if not flags & 0x400:
        latitude = -latitude
    if flags & 0x800:
        longitude = -longitude
    if abs(latitude) > 90 or abs(longitude) > 180:
        raise ValueError('invalid GPS coordinates')
    return {'time': timestamp, 'latitude': latitude, 'longitude': longitude,
            'valid': bool(flags & 0x1000), 'speed_kmh': payload[15],
            'satellites': payload[6] & 15, 'course': flags & 1023}


def decode_cell_scan(packet):
    wifi_count = packet[2]
    count_offset = 10 + wifi_count * 7
    if count_offset + 4 > len(packet) - 2:
        raise ValueError('short Wi-Fi/cell report')
    count = packet[count_offset]
    network = packet[count_offset + 1:count_offset + 4]
    return {'wifi_access_points': wifi_count, 'cell_towers': count,
            'mobile_country_code': int.from_bytes(network[:2], 'big'),
            'mobile_network_code': network[2]}


class TrackerService:
    def __init__(self, device, db_path, http_port, public_host=None, password_hash=None):
        self.device = device
        self.http_port = http_port
        self.token = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        self.public_host = public_host
        self.password_hash = password_hash
        self.failures = []
        self.writer = None
        self.last_seen = None
        self.last_status = {}
        self.last_position = None
        self.last_network_scan = None
        self.last_find_reply = None
        self.db = sqlite3.connect(db_path)
        self.db.execute('CREATE TABLE IF NOT EXISTS events (time TEXT, kind TEXT, detail TEXT)')
        self.db.commit()

    def event(self, kind, detail):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self.db.execute('INSERT INTO events VALUES (?, ?, ?)', (now, kind, json.dumps(detail)))
        self.db.commit()
        print(now, kind, json.dumps(detail), flush=True)

    async def tracker(self, reader, writer):
        buffer = bytearray()
        authenticated = False
        try:
            while data := await asyncio.wait_for(reader.read(2048), timeout=900):
                buffer.extend(data)
                if len(buffer) > MAX_BUFFER:
                    raise ValueError('packet buffer limit exceeded')
                while packet := pop_packet(buffer):
                    kind, payload = packet[3], packet[4:-2]
                    if not authenticated:
                        if kind != 1 or payload[:8].hex() != '0' + self.device:
                            self.event('rejected', {'reason': 'unexpected login'})
                            return
                        authenticated = True
                        if self.writer and self.writer is not writer:
                            self.writer.close()
                        self.writer = writer
                        self.event('login', {'device': self.device, 'firmware_byte': payload[8]})
                        writer.write(HEADER + bytes([packet[2], 1, 1]) + END)
                    else:
                        self.last_seen = datetime.datetime.now(datetime.timezone.utc).isoformat()
                        self.event('packet', {'type': f'{kind:02x}', 'hex': packet.hex()})
                        if kind == 0x13 and len(payload) >= 5:
                            self.last_status = {'battery_percent': payload[0], 'firmware_byte': payload[1],
                                                'timezone_byte': payload[2], 'signal': payload[4]}
                            writer.write(packet)
                        elif kind == 0x49 and len(payload) == 1 and payload[0] in (0, 1):
                            self.last_find_reply = {'state': 'started' if payload[0] else 'stopped', 'time': self.last_seen}
                            self.event('find_acknowledged', self.last_find_reply)
                        elif kind == 0x80:
                            self.event('location_response', {'status': 'received', 'reason_code': payload[0] if payload else None})
                        elif kind == 0x30:
                            now = datetime.datetime.now(datetime.timezone.utc)
                            writer.write(HEADER + bytes([7, 0x30]) + struct.pack('>HBBBBB', now.year, now.month, now.day, now.hour, now.minute, now.second) + END)
                        elif kind in (0x10, 0x11, 0x17, 0x18, 0x19, 0x1a, 0x69) and len(payload) >= 6:
                            writer.write(HEADER + bytes([packet[2], kind]) + payload[:6] + END)
                            if kind in (0x18, 0x19):
                                self.last_network_scan = decode_cell_scan(packet)
                                self.last_network_scan['received_at'] = self.last_seen
                                self.last_network_scan['offline_report'] = kind == 0x19
                                self.event('network_scan', self.last_network_scan)
                            if kind in (0x10, 0x11):
                                try:
                                    self.last_position = decode_gps(payload)
                                    self.last_position['offline_report'] = kind == 0x11
                                    self.event('gps', self.last_position)
                                except ValueError as exc:
                                    self.event('gps_decode_error', {'reason': str(exc)})
                    await writer.drain()
        except (asyncio.TimeoutError, ConnectionError, ValueError, OSError) as exc:
            self.event('connection_closed', {'reason': str(exc), 'unparsed_hex': bytes(buffer[:256]).hex()})
        finally:
            if self.writer is writer:
                self.writer = None
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def web(self, reader, writer):
        try:
            raw = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
            if len(raw) > 8192:
                raise ValueError('headers too large')
            lines = raw.decode('iso-8859-1').split('\r\n')
            method, path, _ = lines[0].split(' ', 2)
            headers = dict(line.split(':', 1) for line in lines[1:] if ':' in line)
            headers = {key.lower(): value.strip() for key, value in headers.items()}
            allowed_hosts = ({self.public_host} if self.public_host else
                             {f'127.0.0.1:{self.http_port}', f'localhost:{self.http_port}'})
            if headers.get('host') not in allowed_hosts:
                raise ValueError('invalid host')
            origin = ('https://' if self.public_host else 'http://') + headers['host']
            cookies = {}
            for part in headers.get('cookie', '').split(';'):
                if '=' in part:
                    key, value = part.strip().split('=', 1)
                    cookies[key] = value
            signed_in = bool(self.password_hash and hmac.compare_digest(cookies.get('tracker_session', ''), self.session))
            extra_headers = ''
            if method == 'POST' and path == '/login':
                if headers.get('origin') != origin:
                    raise ValueError('invalid request origin')
                n = int(headers.get('content-length', '0'))
                if not 1 <= n <= 1024:
                    raise ValueError('invalid request length')
                now = asyncio.get_running_loop().time()
                self.failures = [x for x in self.failures if now - x < 300]
                if len(self.failures) >= 10:
                    raise ValueError('Too many attempts; wait five minutes')
                data = urllib.parse.parse_qs((await reader.readexactly(n)).decode(), strict_parsing=True)
                password = data.get('password', [''])[0]
                salt_hex, hash_hex = (self.password_hash or ':').split(':', 1)
                candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=16384, r=8, p=1).hex()
                if not self.password_hash or not hmac.compare_digest(candidate, hash_hex):
                    self.failures.append(now)
                    raise ValueError('Invalid password')
                self.failures.clear()
                secure = '; Secure' if self.public_host else ''
                extra_headers = f'Set-Cookie: tracker_session={self.session}; HttpOnly; SameSite=Strict; Path=/{secure}\r\nLocation: /\r\n'
                body = b''; content_type = 'text/plain'; status = '303 See Other'
            elif not signed_in:
                if method != 'GET' or path != '/':
                    raise ValueError('sign in required')
                body = b'<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Tracker sign in</title><style>body{font:16px system-ui;background:#edf3f2;color:#17333a;display:grid;place-items:center;height:90vh}main{background:white;padding:32px;border-radius:14px}input,button{font:inherit;padding:10px;border-radius:8px}button{background:#087f70;color:white;border:0}</style></head><body><main><h1>Tracker dashboard</h1><p>Enter the dashboard password.</p><form method="post" action="/login"><input type="password" name="password" required autocomplete="current-password"><button>Sign in</button></form></main></body></html>'
                content_type = 'text/html; charset=utf-8'; status = '200 OK'
            elif method == 'GET' and path == '/':
                html = Path(__file__).with_name('dashboard.html').read_text(encoding='utf-8')
                body = html.replace('__CSRF_TOKEN__', self.token).encode()
                content_type = 'text/html; charset=utf-8'
                status = '200 OK'
            elif method == 'GET' and path == '/api/status':
                rows = self.db.execute('SELECT time,kind,detail FROM events ORDER BY rowid DESC LIMIT 30').fetchall()
                interval_row = self.db.execute("SELECT time,detail FROM events WHERE kind='interval_sent' ORDER BY rowid DESC LIMIT 1").fetchone()
                last_interval = None
                if interval_row:
                    last_interval = {'sent_at': interval_row[0], **json.loads(interval_row[1])}
                result = {'device': self.device, 'connected': bool(self.writer and not self.writer.is_closing()),
                          'last_seen': self.last_seen, 'status': self.last_status, 'position': self.last_position,
                          'network_scan': self.last_network_scan, 'find_reply': self.last_find_reply,
                          'last_interval_sent': last_interval,
                          'events': [{'time': t, 'kind': k, 'detail': json.loads(d)} for t, k, d in rows]}
                body = json.dumps(result).encode(); content_type = 'application/json'; status = '200 OK'
            elif method == 'POST' and path == '/api/interval':
                if headers.get('x-csrf-token') != self.token or headers.get('origin') != origin:
                    raise ValueError('invalid request origin')
                n = int(headers.get('content-length', '0'))
                if n < 1 or n > 512:
                    raise ValueError('invalid request length')
                data = json.loads((await reader.readexactly(n)).decode())
                interval = data.get('seconds')
                if type(interval) is not int or not 10 <= interval <= 7200:
                    raise ValueError('Interval must be 10–7200 seconds')
                if not self.writer or self.writer.is_closing():
                    raise ValueError('Tracker is offline; no command was sent')
                self.writer.write(frame(0x97, struct.pack('>H', interval)))
                await self.writer.drain()
                self.event('interval_sent', {'seconds': interval, 'verification': 'unconfirmed'})
                body = json.dumps({'status': 'sent', 'verified': False}).encode(); content_type = 'application/json'; status = '200 OK'
            elif method == 'POST' and path == '/api/action':
                if headers.get('x-csrf-token') != self.token or headers.get('origin') != origin:
                    raise ValueError('invalid request origin')
                n = int(headers.get('content-length', '0'))
                if n < 1 or n > 512:
                    raise ValueError('invalid request length')
                data = json.loads((await reader.readexactly(n)).decode())
                action = data.get('action')
                commands = {'find_start': (0x49, b'\x01'), 'find_stop': (0x49, b'\x00'),
                            'locate': (0x80, b'')}
                if action not in commands:
                    raise ValueError('Unknown action')
                if not self.writer or self.writer.is_closing():
                    raise ValueError('Tracker is offline; no command was sent')
                kind, payload = commands[action]
                self.writer.write(frame(kind, payload))
                await self.writer.drain()
                self.event('action_sent', {'action': action, 'verification': 'unconfirmed'})
                body = json.dumps({'status': 'sent', 'verified': False}).encode(); content_type = 'application/json'; status = '200 OK'
            else:
                body = b'Not found'; content_type = 'text/plain'; status = '404 Not Found'
        except (Exception, asyncio.IncompleteReadError) as exc:
            body = json.dumps({'error': str(exc)}).encode(); content_type = 'application/json'; status = '400 Bad Request'; extra_headers = ''
        try:
            writer.write((f'HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n{extra_headers}Connection: close\r\n\r\n').encode() + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


async def run(args):
    password_hash = Path(args.password_file).read_text(encoding='ascii').strip()
    service = TrackerService(args.device, args.db, args.web_port, args.public_host, password_hash)
    tracker = await asyncio.start_server(service.tracker, '0.0.0.0', args.tracker_port)
    web = await asyncio.start_server(service.web, '127.0.0.1', args.web_port)
    print(f'Tracker TCP {args.tracker_port}; dashboard 127.0.0.1:{args.web_port}', flush=True)
    async with tracker, web:
        await asyncio.gather(tracker.serve_forever(), web.serve_forever())


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--device', required=True)
    p.add_argument('--db', default='tracker.db')
    p.add_argument('--tracker-port', type=int, default=15199)
    p.add_argument('--web-port', type=int, default=18788)
    p.add_argument('--public-host', required=True, help='HTTPS dashboard hostname')
    p.add_argument('--password-file', required=True, help='Protected file containing scrypt password hash')
    a = p.parse_args()
    if len(a.device) != 15 or not a.device.isascii() or not a.device.isdigit():
        p.error('--device must be a 15-digit identifier')
    asyncio.run(run(a))
