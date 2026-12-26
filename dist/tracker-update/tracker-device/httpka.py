"""Keep-alive HTTP(S) client for the ZX910 tracker (usocket + ussl).

QuecPython's `request` module opens a fresh TLS connection for every call (the
handshake costs ~1.5 s on this modem). This client keeps one connection per
(scheme, host, port), reuses it for subsequent POSTs, and reconnects when the
server closes it, the connection went stale, or a socket error happens.

Public API:
    post(url, data, headers=None, timeout=30) -> int HTTP status code
    close_all()
"""

_CONNS = {}
_IDLE_MS = 120000      # reuse a connection only if used in the last 2 minutes
_REUSE_TIMEOUT_S = 8   # fail fast on a stale reused connection before redial


def _parse(url):
    if url.startswith('https://'):
        secure, rest = True, url[8:]
    elif url.startswith('http://'):
        secure, rest = False, url[7:]
    else:
        secure, rest = True, url
    slash = rest.find('/')
    if slash < 0:
        hostport, path = rest, '/'
    else:
        hostport, path = rest[:slash], rest[slash:]
    # MicroPython's str has no partition(); split on the first colon manually.
    colon = hostport.find(':')
    if colon < 0:
        host, port = hostport, ''
    else:
        host, port = hostport[:colon], hostport[colon + 1:]
    if not host:
        raise ValueError('invalid url')
    port = int(port) if port else (443 if secure else 80)
    return secure, host, port, path or '/'


def _resolve(host, port):
    import usocket
    try:
        return usocket.getaddrinfo(host, port)[0][-1]
    except Exception:
        pass
    try:
        return (usocket.gethostbyname(host), port)
    except Exception:
        pass
    return (host, port)


def _dial(secure, host, port, timeout):
    import usocket
    sock = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(_resolve(host, port))
        if secure:
            import ussl
            sock = ussl.wrap_socket(sock, server_hostname=host)
            try:
                sock.settimeout(timeout)
            except Exception:
                pass
        return sock
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _close(key):
    item = _CONNS.pop(key, None)
    if item is not None:
        try:
            item[0].close()
        except Exception:
            pass


def close_all():
    for key in list(_CONNS):
        _close(key)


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
            raise OSError('short write')
        sent += n
    return sent


def _read(sock, n):
    if hasattr(sock, 'read'):
        return sock.read(n)
    return sock.recv(n)


def _readline(sock):
    if hasattr(sock, 'readline'):
        line = sock.readline()
    else:
        line = b''
        while not line.endswith(b'\n'):
            chunk = _read(sock, 1)
            if not chunk:
                break
            line += chunk
    if not line:
        raise OSError('connection closed')
    return line

def _read_response(sock):
    head = b''
    while True:
        line = _readline(sock)
        head += line
        if line in (b'\r\n', b'\n'):
            break
    first = head.split(b'\r\n')[0].decode()
    parts = first.split()
    status = 0
    if len(parts) >= 2:
        try:
            status = int(parts[1])
        except Exception:
            status = 0
    http10 = first.startswith('HTTP/1.0')
    cl = -1
    chunked = False
    conn = b''
    for line in head.split(b'\r\n')[1:]:
        low = line.lower()
        if low.startswith(b'content-length:'):
            try:
                cl = int(line.split(b':', 1)[1].strip())
            except Exception:
                cl = 0
        elif low.startswith(b'transfer-encoding:') and b'chunked' in low:
            chunked = True
        elif low.startswith(b'connection:'):
            conn = low.split(b':', 1)[1].strip()
    close_after = (b'close' in conn) or (http10 and b'keep-alive' not in conn)
    if chunked:
        while True:
            line = _readline(sock)
            try:
                size = int(line.strip().split(b';')[0], 16)
            except Exception:
                raise OSError('bad chunk size')
            if size == 0:
                while True:
                    trailer = _readline(sock)
                    if trailer in (b'\r\n', b'\n'):
                        break
                break
            left = size
            while left > 0:
                part = _read(sock, left)
                if not part:
                    raise OSError('connection closed')
                left -= len(part)
            _readline(sock)
    elif cl > 0:
        left = cl
        while left > 0:
            part = _read(sock, left)
            if not part:
                raise OSError('connection closed')
            left -= len(part)
    elif cl < 0:
        close_after = True   # unknown body length; do not reuse
    return status, close_after


def post(url, data, headers=None, timeout=30):
    """POST `data` to `url` and return the integer HTTP status code."""
    if isinstance(data, str):
        data = data.encode()
    secure, host, port, path = _parse(url)
    key = (secure, host, port)
    host_hdr = host if port in (80, 443) else '%s:%d' % (host, port)
    hdrs = {'Host': host_hdr, 'Connection': 'keep-alive',
            'Content-Type': 'application/json'}
    if headers:
        hdrs.update(headers)
    hdrs['Content-Length'] = str(len(data))
    request = ('POST %s HTTP/1.1\r\n' % path).encode()
    for name, value in hdrs.items():
        request += ('%s: %s\r\n' % (name, value)).encode()
    request += b'\r\n' + data

    import utime
    item = _CONNS.get(key)
    if item is not None:
        conn, last = item
        if utime.ticks_diff(utime.ticks_ms(), last) > _IDLE_MS:
            _close(key)
        else:
            try:
                try:
                    conn.settimeout(_REUSE_TIMEOUT_S)
                except Exception:
                    pass
                _send_all(conn, request)
                status, close_after = _read_response(conn)
                if close_after:
                    _close(key)
                else:
                    _CONNS[key] = (conn, utime.ticks_ms())
                return status
            except Exception:
                _close(key)

    conn = _dial(secure, host, port, timeout)
    try:
        _send_all(conn, request)
        status, close_after = _read_response(conn)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        raise
    if close_after:
        try:
            conn.close()
        except Exception:
            pass
    else:
        _CONNS[key] = (conn, utime.ticks_ms())
    return status
