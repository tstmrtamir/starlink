"""Host-side tests for the keep-alive HTTP client."""
import types
import unittest
from unittest.mock import patch

import httpka


class FakeSocket:
    def __init__(self, response=b''):
        self.buf = bytearray(response)
        self.sent = []
        self.closed = False
        self.timeout = None

    def settimeout(self, t):
        self.timeout = t

    def write(self, data):
        self.sent.append(bytes(data))
        return len(data)

    def readline(self):
        i = self.buf.find(b'\n')
        if i < 0:
            data = bytes(self.buf)
            self.buf = bytearray()
            return data
        data = bytes(self.buf[:i + 1])
        del self.buf[:i + 1]
        return data

    def read(self, n):
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data

    def close(self):
        self.closed = True


UT = types.SimpleNamespace(ticks_ms=lambda: 1000, ticks_diff=lambda a, b: a - b)


class HttpKaTests(unittest.TestCase):
    def setUp(self):
        httpka._CONNS.clear()

    def tearDown(self):
        httpka._CONNS.clear()

    def test_parse(self):
        self.assertEqual(httpka._parse('https://zx.gps.mn'),
                         (True, 'zx.gps.mn', 443, '/'))
        self.assertEqual(httpka._parse('https://h:8443/x'),
                         (True, 'h', 8443, '/x'))
        self.assertEqual(httpka._parse('http://h'),
                         (False, 'h', 80, '/'))
        self.assertEqual(httpka._parse('https://h/a?b=1'),
                         (True, 'h', 443, '/a?b=1'))

    def test_read_response_content_length(self):
        sock = FakeSocket(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n'
                          b'Connection: keep-alive\r\n\r\n{}')
        status, close_after = httpka._read_response(sock)
        self.assertEqual(status, 200)
        self.assertFalse(close_after)

    def test_read_response_chunked(self):
        raw = (b'HTTP/1.1 400 Bad Request\r\nTransfer-Encoding: chunked\r\n'
               b'Connection: keep-alive\r\n\r\n'
               b'3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n')
        status, close_after = httpka._read_response(FakeSocket(raw))
        self.assertEqual(status, 400)
        self.assertFalse(close_after)

    def test_post_reuses_connection_across_calls(self):
        body = b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\n{}'
        conn = FakeSocket(body)
        dials = []

        def dial(secure, host, port, timeout):
            dials.append(1)
            return conn

        with patch.dict('sys.modules', utime=UT), \
             patch.object(httpka, '_dial', dial):
            self.assertEqual(httpka.post('https://h/x', b'{}'), 200)
            conn.buf = bytearray(body)
            self.assertEqual(httpka.post('https://h/x', b'{}'), 200)
        self.assertEqual(len(dials), 1)

    def test_connection_close_response_is_dropped(self):
        body = b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}'
        conn = FakeSocket(body)
        with patch.dict('sys.modules', utime=UT), \
             patch.object(httpka, '_dial', lambda *a: conn):
            self.assertEqual(httpka.post('https://h/', b'{}'), 200)
        self.assertTrue(conn.closed)
        self.assertEqual(httpka._CONNS, {})


if __name__ == '__main__':
    unittest.main()
