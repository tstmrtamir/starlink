"""PC-only ZX910 bench test: measure per-POST HTTPS timing to detect TLS reuse.

If the first POST is much slower than the rest (a full TLS handshake) and the
remaining POSTs are fast, the modem is reusing the TLS session. If every POST is
similarly slow, each one re-handshakes and there is data to save by reusing the
session.
"""
import time

from install_new import FIRMWARE, command, query, serial, comports


SETUP = """
def ping(url):
    start = utime.ticks_ms()
    try:
        resp = request.post(url, data='{}',
                            headers={'Content-Type': 'application/json'}, timeout=30)
        code = resp.status_code
        try:
            resp.close()
        except Exception:
            pass
        return '%d:%d' % (code, utime.ticks_diff(utime.ticks_ms(), start))
    except Exception:
        return 'ERR:%d' % utime.ticks_diff(utime.ticks_ms(), start)
"""


def test_http(port):
    command(port, 'import modem,utime,request,sys;sys.path.append("/usr");import config')
    if query(port, 'modem.getDevFwVersion()') != FIRMWARE:
        raise RuntimeError('Expected the tested QuecPython build.')
    command(port, 'exec(' + repr(SETUP) + ')')
    for i in range(6):
        try:
            result = query(port, "ping(config.SERVER_URL)")
        except Exception as exc:
            result = 'ERR:%s' % exc
        print('POST %d: %s' % (i + 1, result), flush=True)
        time.sleep(2)


def run():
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
            test_http(port)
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
    run()

