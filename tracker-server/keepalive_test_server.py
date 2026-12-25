"""Tiny HTTPS keep-alive test server for the ZX910 keep-alive bench.

Serves HTTP/1.1 with keep-alive and logs each connection id + request count, so
we can prove the device reused one TCP/TLS connection for several POSTs.

Example (on the VPS):
    openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem \
        -days 30 -subj "/CN=YOUR.VPS.HOST"
    python3 keepalive_test_server.py --port 8443 --cert cert.pem --key key.pem
"""
import argparse
import asyncio
import itertools
import ssl


async def handle(reader, writer, counter):
    cid = next(counter)
    peer = writer.get_extra_info('peername')
    count = 0
    print('conn %d opened from %s' % (cid, peer), flush=True)
    try:
        while True:
            try:
                head = await reader.readuntil(b'\r\n\r\n')
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                    ConnectionError):
                break
            lines = head.decode('iso-8859-1').split('\r\n')
            request_line = lines[0] if lines else ''
            headers = {}
            for line in lines[1:]:
                if ':' in line:
                    k, v = line.split(':', 1)
                    headers[k.strip().lower()] = v.strip()
            try:
                n = int(headers.get('content-length', '0') or 0)
            except ValueError:
                n = 0
            if n:
                try:
                    await reader.readexactly(n)
                except asyncio.IncompleteReadError:
                    break
            count += 1
            close = headers.get('connection', '').lower() == 'close'
            body = b'{"ok":true}'
            conn_hdr = b'close' if close else b'keep-alive'
            writer.write(b'HTTP/1.1 200 OK\r\n'
                         b'Content-Type: application/json\r\n'
                         b'Content-Length: ' + str(len(body)).encode() + b'\r\n'
                         b'Connection: ' + conn_hdr + b'\r\n\r\n' + body)
            await writer.drain()
            print('conn %d request %d %s' % (cid, count, request_line), flush=True)
            if close:
                break
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        print('conn %d closed after %d requests' % (cid, count), flush=True)


async def serve(args):
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(args.cert, args.key)
    counter = itertools.count(1)
    server = await asyncio.start_server(
        lambda r, w: handle(r, w, counter), args.host, args.port, ssl=context)
    print('listening on %s:%d (TLS)' % (args.host, args.port), flush=True)
    async with server:
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--cert', required=True)
    parser.add_argument('--key', required=True)
    asyncio.run(serve(parser.parse_args()))


if __name__ == '__main__':
    main()
