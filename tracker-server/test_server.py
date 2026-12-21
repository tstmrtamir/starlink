import asyncio
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from server import TrackerService, pop_packet, frame, decode_gps, decode_cell_scan


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        salt = bytes(16)
        digest = hashlib.scrypt(b'correct horse battery', salt=salt, n=16384, r=8, p=1).hex()
        self.service = TrackerService('123456789012345', Path(self.tmp.name) / 'test.db', 18788, password_hash=f'{salt.hex()}:{digest}')
        self.listener = await asyncio.start_server(self.service.tracker, '127.0.0.1', 0)
        self.port = self.listener.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.listener.close()
        await self.listener.wait_closed()
        await asyncio.sleep(0.05)
        self.service.db.close()
        self.tmp.cleanup()

    async def test_observed_login_and_concatenated_packets(self):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        login = bytes.fromhex('78780d010123456789012345070d0a')
        writer.write(login[:5]); await writer.drain()
        writer.write(login[5:]); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(7), 2), bytes.fromhex('78780d01010d0a'))
        status = bytes.fromhex('787807135507080a640d0a')
        writer.write(status + bytes.fromhex('787801300d0a')); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(len(status)), 2), status)
        reply = await asyncio.wait_for(reader.readexactly(13), 2)
        self.assertEqual(reply[:4], bytes.fromhex('78780730'))
        self.assertEqual(self.service.last_status['battery_percent'], 85)
        writer.close(); await writer.wait_closed()

    async def test_unrecognized_device_is_not_acknowledged(self):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        writer.write(bytes.fromhex('78780d010359339078217485070d0a')); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b'')
        writer.close(); await writer.wait_closed()

    async def test_api_requires_origin_and_sends_interval(self):
        dashboard = await asyncio.start_server(self.service.web, '127.0.0.1', 0)
        self.service.http_port = dashboard.sockets[0].getsockname()[1]
        port = self.service.http_port
        device_reader, device_writer = await asyncio.open_connection('127.0.0.1', self.port)
        device_writer.write(bytes.fromhex('78780d010123456789012345070d0a'))
        await device_writer.drain()
        await device_reader.readexactly(7)

        async def post(headers):
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            body = b'{"seconds":80}'
            request = (f'POST /api/interval HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                       f'Content-Length: {len(body)}\r\n{headers}\r\n').encode() + body
            writer.write(request); await writer.drain()
            result = await reader.read()
            writer.close(); await writer.wait_closed()
            return result

        denied = await post('')
        self.assertIn(b'400 Bad Request', denied)
        headers = (f'Origin: http://127.0.0.1:{port}\r\n'
                   f'X-CSRF-Token: {self.service.token}\r\n'
                   f'Cookie: tracker_session={self.service.session}\r\n')
        accepted = await post(headers)
        self.assertIn(b'200 OK', accepted)
        self.assertEqual(await asyncio.wait_for(device_reader.readexactly(8), 2), bytes.fromhex('7878039700500d0a'))
        self.service.db.executemany('INSERT INTO events VALUES (?, ?, ?)', [('2026-01-01T00:00:00+00:00', 'test_event', '{}')] * 35)
        self.service.db.commit()
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        request = (f'GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                   f'Cookie: tracker_session={self.service.session}\r\n\r\n')
        writer.write(request.encode()); await writer.drain()
        response = await reader.read()
        status = json.loads(response.split(b'\r\n\r\n', 1)[1])
        self.assertEqual(status['last_interval_sent']['seconds'], 80)
        self.assertEqual(status['last_interval_sent']['verification'], 'unconfirmed')
        writer.close(); await writer.wait_closed()
        device_writer.close(); await device_writer.wait_closed()
        dashboard.close(); await dashboard.wait_closed()

    async def test_login_requires_password_and_sets_cookie(self):
        dashboard = await asyncio.start_server(self.service.web, '127.0.0.1', 0)
        port = dashboard.sockets[0].getsockname()[1]
        self.service.http_port = port
        async def login(password):
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            body = ('password=' + password).encode()
            request = (f'POST /login HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                       f'Origin: http://127.0.0.1:{port}\r\nContent-Length: {len(body)}\r\n\r\n').encode() + body
            writer.write(request); await writer.drain()
            result = await reader.read()
            writer.close(); await writer.wait_closed()
            return result
        self.assertIn(b'400 Bad Request', await login('wrong'))
        response = await login('correct+horse+battery')
        self.assertIn(b'303 See Other', response)
        self.assertIn(b'HttpOnly; SameSite=Strict', response)
        dashboard.close(); await dashboard.wait_closed()

    async def test_find_and_location_actions(self):
        dashboard = await asyncio.start_server(self.service.web, '127.0.0.1', 0)
        port = dashboard.sockets[0].getsockname()[1]
        self.service.http_port = port
        device_reader, device_writer = await asyncio.open_connection('127.0.0.1', self.port)
        device_writer.write(bytes.fromhex('78780d010123456789012345070d0a'))
        await device_writer.drain()
        await device_reader.readexactly(7)
        async def send_action(action, token):
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            body = ('{"action":"' + action + '"}').encode()
            headers = (f'POST /api/action HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                       f'Origin: http://127.0.0.1:{port}\r\nX-CSRF-Token: {token}\r\n'
                       f'Cookie: tracker_session={self.service.session}\r\nContent-Length: {len(body)}\r\n\r\n')
            writer.write(headers.encode() + body); await writer.drain()
            result = await reader.read()
            writer.close(); await writer.wait_closed()
            return result
        self.assertIn(b'400 Bad Request', await send_action('find_start', 'wrong'))
        for action, expected in [('find_start', '78780249010d0a'), ('find_stop', '78780249000d0a'), ('locate', '787801800d0a')]:
            self.assertIn(b'200 OK', await send_action(action, self.service.token))
            self.assertEqual(await asyncio.wait_for(device_reader.readexactly(len(bytes.fromhex(expected))), 2), bytes.fromhex(expected))
        device_writer.close(); await device_writer.wait_closed()
        dashboard.close(); await dashboard.wait_closed()

    def test_interval_encoding(self):
        self.assertEqual(frame(0x97, (80).to_bytes(2, 'big')).hex(), '7878039700500d0a')

    def test_incomplete_frame(self):
        data = bytearray.fromhex('787807135507')
        self.assertIsNone(pop_packet(data))
        self.assertEqual(data.hex(), '787807135507')

    def test_observed_cell_report(self):
        raw = '787800182612040410110301ac5800000021000f3b2a3800000021000f3b2b3800000021000f3b2a38000d0a'
        data = bytearray.fromhex(raw)
        self.assertEqual(pop_packet(data).hex(), raw)
        self.assertFalse(data)

    def test_extended_status_report(self):
        raw = '787816135607080a5a010000000000004500051a0c040c1b3a0d0a'
        data = bytearray.fromhex(raw)
        self.assertEqual(pop_packet(data).hex(), raw)
        self.assertFalse(data)

    def test_find_response(self):
        data = bytearray.fromhex('78780149010d0a')
        self.assertEqual(pop_packet(data).hex(), '78780149010d0a')

    def test_actual_location_reply_and_wifi_report(self):
        ack = '787802800d0a'
        report = ('787808182612040457528ca6df00cb0826003192ae8a003294d2bc9756d4348a693d05'
                  'b4483cc416c8d584b0461ad6dd9e019c496a962e35c3c04a6a962e35d7984a0301ac58'
                  '00000021000a0d022400000021000a0d022400000021000a0d0224000d0a')
        data = bytearray.fromhex(ack + report)
        self.assertEqual(pop_packet(data).hex(), ack)
        parsed = pop_packet(data)
        self.assertEqual(parsed.hex(), report)
        scan = decode_cell_scan(parsed)
        self.assertEqual(scan['wifi_access_points'], 8)
        self.assertEqual(scan['cell_towers'], 3)
        self.assertEqual(scan['mobile_country_code'], 428)
        self.assertEqual(scan['mobile_network_code'], 88)
        self.assertFalse(data)
        offline = bytearray.fromhex(report)
        offline[3] = 0x19
        self.assertEqual(pop_packet(offline)[3], 0x19)
        self.assertFalse(offline)

    def test_documented_gps_frame(self):
        raw = '787812100a03170f32179c026b3f3e0c22ad651f34600d0a'
        packet = pop_packet(bytearray.fromhex(raw))
        location = decode_gps(packet[4:-2])
        self.assertTrue(location['valid'])
        self.assertAlmostEqual(location['latitude'], 22.5461, places=4)
        self.assertEqual(location['speed_kmh'], 31)


if __name__ == '__main__':
    unittest.main()

