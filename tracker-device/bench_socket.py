"""PC-only ZX910 bench: probe usocket/ussl and compare fresh vs reused HTTPS.

Part A: report which socket/TLS modules exist on the device.
Part B: time two fresh TCP+TLS connections (connect, TLS wrap, HTTP exchange).
Part C: open one connection and send several requests on it (keep-alive) to see
        whether the modem can reuse the TLS session instead of re-handshaking.
"""
import argparse
import time
from urllib.parse import urlsplit

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
import usocket
import utime
try:
    import ussl
except Exception:
    ussl = None

def has(mod):
    try:
        __import__(mod)
        return True
    except Exception:
        return False

def mods():
    return 'usocket=%s ussl=%s wrap_socket=%s ssl=%s request=%s' % (
        has('usocket'), has('ussl'),
        bool(ussl) and hasattr(ussl, 'wrap_socket'),
        has('ssl'), has('request'))

def _resolve(host, port):
    try:
        return usocket.getaddrinfo(host, port)[0][-1]
    except Exception:
        pass
    try:
        return (usocket.gethostbyname(host), port)
    except Exception:
        pass
    return (host, port)

def _send_all(sock, data):
    sent = 0
    while sent < len(data):
        if hasattr(sock, 'write'):
            n = sock.write(data[sent:])
        else:
            n = sock.send(data[sent:])
        if n is None:
            return len(data)
        if not n:
            break
        sent += n
    return sent

def _recv(sock, n):
    if hasattr(sock, 'recv'):
        return sock.recv(n)
    if hasattr(sock, 'read'):
        return sock.read(n)
    raise OSError('no recv/read')

def _readline(sock):
    if hasattr(sock, 'readline'):
        return sock.readline()
    line = b''
    while not line.endswith(b'\\n'):
        chunk = _recv(sock, 1)
        if not chunk:
            break
        line += chunk
    return line

def _read_http(sock):
    head = b''
    while True:
        line = _readline(sock)
        if not line:
            break
        head += line
        if line in (b'\\r\\n', b'\\n'):
            break
    cl = -1
    chunked = False
    for line in head.split(b'\\r\\n')[1:]:
        low = line.lower()
        if low.startswith(b'content-length:'):
            try:
                cl = int(line.split(b':', 1)[1].strip())
            except Exception:
                cl = 0
        elif low.startswith(b'transfer-encoding:') and b'chunked' in low:
            chunked = True
    body = b''
    if chunked:
        while True:
            size_line = _readline(sock)
            if not size_line:
                break
            try:
                size = int(size_line.strip().split(b';')[0], 16)
            except Exception:
                size = 0
            if size == 0:
                while True:
                    trailer = _readline(sock)
                    if not trailer or trailer in (b'\\r\\n', b'\\n'):
                        break
                break
            chunk = b''
            while len(chunk) < size:
                part = _recv(sock, size - len(chunk))
                if not part:
                    break
                chunk += part
            body += chunk
            _readline(sock)
    elif cl > 0:
        while len(body) < cl:
            part = _recv(sock, cl - len(body))
            if not part:
                break
            body += part
    return head, body

def _connect(host, port):
    s = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
    s.settimeout(6)
    s.connect(_resolve(host, port))
    return s

def _wrap(s, host):
    ss = ussl.wrap_socket(s, server_hostname=host)
    try:
        ss.settimeout(6)
    except Exception:
        pass
    return ss

def _req(host, path, keep):
    return ('POST %s HTTP/1.1\\r\\nHost: %s\\r\\nContent-Type: application/json\\r\\nContent-Length: 2\\r\\nConnection: %s\\r\\n\\r\\n{}' % (
        path, host, 'keep-alive' if keep else 'close')).encode()

def _line(head):
    return head.split(b'\\r\\n')[0].decode() if head else 'none'

def fresh(host, port, path):
    s = None
    ss = None
    try:
        t0 = utime.ticks_ms()
        s = _connect(host, port)
        t1 = utime.ticks_ms()
        ss = _wrap(s, host)
        t2 = utime.ticks_ms()
        _send_all(ss, _req(host, path, False))
        head, body = _read_http(ss)
        t3 = utime.ticks_ms()
        return 'conn=%d tls=%d req=%d total=%d status=%s' % (
            utime.ticks_diff(t1, t0), utime.ticks_diff(t2, t1),
            utime.ticks_diff(t3, t2), utime.ticks_diff(t3, t0), _line(head))
    except Exception as e:
        return 'ERR:%s' % e
    finally:
        if ss is not None:
            try:
                ss.close()
            except Exception:
                pass
        elif s is not None:
            try:
                s.close()
            except Exception:
                pass

_conn = None

def open_conn(host, port):
    global _conn
    try:
        t0 = utime.ticks_ms()
        s = _connect(host, port)
        t1 = utime.ticks_ms()
        _conn = _wrap(s, host)
        t2 = utime.ticks_ms()
        return 'conn=%d tls=%d total_handshake=%d' % (
            utime.ticks_diff(t1, t0), utime.ticks_diff(t2, t1),
            utime.ticks_diff(t2, t0))
    except Exception as e:
        return 'ERR:%s' % e

def on_conn(host, path):
    try:
        t0 = utime.ticks_ms()
        _send_all(_conn, _req(host, path, True))
        head, body = _read_http(_conn)
        ms = utime.ticks_diff(utime.ticks_ms(), t0)
        return 'req=%d status=%s close=%s' % (ms, _line(head), b'close' in head.lower())
    except Exception as e:
        return 'ERR:%s' % e

def close_conn():
    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
        _conn = None

def methods():
    if _conn is None:
        return 'no conn'
    return ','.join([x for x in dir(_conn) if not x.startswith('__')])

"""


def target_from_url(url, default_port=443, default_path='/'):
    parts = urlsplit(url)
    return parts.hostname or '', parts.port or default_port, parts.path or default_path


def test_socket(port, args):
    command(port, 'import modem,utime,sys;sys.path.append("/usr");import config')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Expected the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    print('modules:', query(port, "mods()"), flush=True)
    host, hport, path = args.host, args.port, args.path
    if not host:
        host, hport, path = target_from_url(query(port, 'config.SERVER_URL'),
                                            args.port, args.path)
    print('target:', host, hport, path, flush=True)
    for i in range(2):
        try:
            r = query(port, "fresh('%s', %d, '%s')" % (host, hport, path))
        except Exception as exc:
            r = 'ERR:%s' % exc
        print('fresh %d: %s' % (i + 1, r), flush=True)
        time.sleep(1.5)
    try:
        print('open_conn:', query(port, "open_conn('%s', %d)" % (host, hport)), flush=True)
        print('methods:', query(port, 'methods()'), flush=True)
        for i in range(4):
            r = query(port, "on_conn('%s', '%s')" % (host, path))
            print('reuse %d: %s' % (i + 1, r), flush=True)
            time.sleep(0.5)
    except Exception as exc:
        print('reuse ERR:', exc, flush=True)
    finally:
        try:
            query(port, 'close_conn()')
        except Exception:
            pass


def run(args):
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
            test_socket(port, args)
        finally:
            port.write(b'\x04')
        end = time.monotonic() + 15
        while time.monotonic() < end:
            line = port.readline()
            if line.startswith(b'[wdt]'):
                print('Probe complete. Tracker restarted.')
                return
        raise RuntimeError('Tracker restart unconfirmed. Check the USB connection.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='')
    parser.add_argument('--port', type=int, default=443)
    parser.add_argument('--path', default='/')
    run(parser.parse_args())
