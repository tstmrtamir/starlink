"""ICOE GNSS module for the ZX910 (QuecPython on Quectel EG800Z-EU).

Wiring (discovered by brute-force):
    enable pin -> GPIO7  (drive HIGH to power on the ICOE GNSS chip)
    NMEA UART  -> UART2  @ 115200 baud, 8N1

Usage:
    import gnss
    gnss.init()
    pos = gnss.get_position()          # dict, or None while searching
    if pos:
        print(pos['lat'], pos['lon'], pos['fix'], pos['sats'])
"""

from machine import Pin, UART
import utime
import config

_uart = None
_buf = b''


def init():
    """Power on the GNSS chip and open its NMEA UART."""
    global _uart
    Pin(Pin.GPIO7, Pin.OUT, Pin.PULL_DISABLE, 1)
    _uart = UART(UART.UART2, 115200, 8, 0, 1, 0)


def power_on():
    Pin(Pin.GPIO7, Pin.OUT, Pin.PULL_DISABLE, 1)


def power_off():
    global _buf
    Pin(Pin.GPIO7, Pin.OUT, Pin.PULL_DISABLE, 0)
    _buf = b''


def _discard_pending():
    # A retry or an always-on receiver can also have old sentences queued.
    global _buf
    _buf = b''
    pending = _uart.any()
    while pending > 0:
        chunk = _uart.read(min(pending, 512))
        if not chunk:
            return False
        pending -= len(chunk)
    return True


def _frame(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return ('$%s*%02X\r\n' % (body, checksum)).encode()


def _time(utc):
    year, month, day, hour, minute, second = utc[:6]
    if not (2025 <= year <= 2099 and 1 <= month <= 12 and
            1 <= day <= 31 and 0 <= hour < 24 and
            0 <= minute < 60 and 0 <= second < 60):
        raise ValueError('Invalid UTC clock')
    return _frame('AIDTIME,%d,%d,%d,%d,%d,%d,0' % (
        year, month, day, hour, minute, second))


def _dm(value, limit):
    if not -limit <= value <= limit:
        raise ValueError('Coordinate outside range')
    value = abs(value)
    degrees = int(value)
    minutes = int((value - degrees) * 60000000 + 0.5)
    if minutes >= 60000000:
        degrees += 1
        minutes = 0
    prefix = '%02d' if limit == 90 else '%03d'
    return (prefix % degrees) + '%02d.%06d' % (minutes // 1000000, minutes % 1000000)


def _position(lat, lon):
    # Factory template includes a trailing comma before the checksum.
    return _frame('AIDPOS,%s,%s,%s,%s,0.0,' % (
        _dm(lat, 90), 'S' if lat < 0 else 'N',
        _dm(lon, 180), 'W' if lon < 0 else 'E'))


def _send(uart, packet):
    if uart.write(packet) != len(packet):
        raise OSError('Incomplete GNSS UART write')


def _dm_to_dd(coord, direction):
    """ddmm.mmmm (+ N/S/E/W) -> signed decimal degrees."""
    if not coord:
        return None
    try:
        v = float(coord)
    except Exception:
        return None
    if direction not in ('N', 'S', 'E', 'W') or v != v or v < 0 or v > 18000:
        return None
    deg = int(v // 100)
    minutes = v - deg * 100.0
    limit = 90 if direction in ('N', 'S') else 180
    if minutes < 0 or minutes >= 60 or deg > limit or (deg == limit and minutes != 0):
        return None
    dd = deg + (v - deg * 100.0) / 60.0
    return -dd if direction in ('S', 'W') else dd


def _parse(line):
    line = line.strip()
    if not line.startswith('$') or '*' not in line:
        return None
    body, checksum = line[1:].rsplit('*', 1)
    if len(checksum) != 2:
        return None
    value = 0
    for c in body:
        value ^= ord(c)
    try:
        if value != int(checksum, 16):
            return None
    except ValueError:
        return None
    f = body.split(',')
    if not f or len(f) < 2:
        return None
    kind = f[0][-3:]
    if kind == 'GSV' and len(f) >= 4:
        try:
            return {'type': 'GSV', 'view': int(f[3])}
        except ValueError:
            return None
    if kind == 'GGA' and len(f) >= 10:
        try:
            fix = int(f[6]) if f[6] else 0
            sats = int(f[7]) if f[7] else 0
            hdop = float(f[8]) if f[8] else None
            alt = float(f[9]) if f[9] else None
        except ValueError:
            return None
        if f[3] not in ('N', 'S') or f[5] not in ('E', 'W'):
            return None
        return {
            'type': 'GGA',
            'time': f[1],
            'lat': _dm_to_dd(f[2], f[3]),
            'lon': _dm_to_dd(f[4], f[5]),
            'fix': fix,
            'sats': sats,
            'hdop': hdop,
            'alt': alt,
        }
    if kind == 'RMC' and len(f) >= 8:
        if f[4] not in ('N', 'S') or f[6] not in ('E', 'W'):
            return None
        try:
            speed = float(f[7]) if f[7] else None
        except ValueError:
            return None
        return {
            'type': 'RMC',
            'time': f[1],
            'valid': f[2] == 'A',
            'lat': _dm_to_dd(f[3], f[4]),
            'lon': _dm_to_dd(f[5], f[6]),
            'speed': speed,  # knots
        }
    return None


def _read_line():
    """Return one complete NMEA line (str) from the UART, or None."""
    global _buf
    n = _uart.any()
    if n:
        d = _uart.read(n)
        if d:
            _buf += d
            if len(_buf) > 4096:
                _buf = _buf[-4096:]
    if b'\n' in _buf:
        raw, _buf = _buf.split(b'\n', 1)
        try:
            return raw.decode('ascii')
        except Exception:
            return str(raw)
    return None


def usable_fix(p):
    # Skip estimated, manual and simulated fixes. Keep searching within
    # the existing acquisition window if satellite geometry is poor.
    hdop = p.get('hdop')
    return (p['fix'] in (1, 2, 3, 4, 5)
            and p['lat'] is not None and p['lon'] is not None
            and p['sats'] >= getattr(config, 'GNSS_MIN_SATS', 5)
            and hdop is not None and 0 < hdop <= getattr(config, 'GNSS_MAX_HDOP', 3.5))


def get_position(timeout_ms=1000, tick=None, assist=None):
    """Block up to timeout_ms reading NMEA; return latest valid fix dict
    (with speed merged from RMC), or None if no valid fix yet."""
    if _uart is None:
        init()
    if not _discard_pending():
        return None
    if assist:
        try:
            assist(_uart)
        except Exception as exc:
            print('[aid] continuing unaided:', exc)
    gga = None
    rmc = None
    fix_deadline = None
    start = utime.ticks_ms()
    end = utime.ticks_add(start, timeout_ms)
    lines = 0
    peak_view = 0
    while utime.ticks_diff(end, utime.ticks_ms()) > 0:
        line = _read_line()
        if line:
            lines += 1
            if line.strip() == '$OK*04':
                print('[aid] receiver OK')
            elif line.startswith('$ERR'):
                print('[aid] receiver error')
            elif line.startswith('$EPHABNORMAL,1*') and not peak_view:
                print('[aid] incomplete ephemeris')
            p = _parse(line)
            if p and p['type'] == 'GSV':
                # Per-talker visibility is diagnostic only. GGA can stay empty
                # until the first fix even while the receiver sees satellites.
                peak_view = max(peak_view, p['view'])
            elif p and p['type'] == 'GGA':
                if usable_fix(p):
                    gga = p
                    if fix_deadline is None:
                        fix_deadline = utime.ticks_add(utime.ticks_ms(), 1500)
                else:
                    gga = None
                    fix_deadline = None
                    rmc = None
            elif p and p['type'] == 'RMC' and p.get('valid'):
                rmc = p
                speed_ticks = utime.ticks_ms()
        if tick:
            tick()
        if fix_deadline is not None and utime.ticks_diff(fix_deadline, utime.ticks_ms()) <= 0:
            break
        utime.sleep_ms(10)
    print('[gnss] fix=%s elapsed_ms=%d lines=%d peak_gsv=%d' % (
        bool(gga), utime.ticks_diff(utime.ticks_ms(), start), lines, peak_view))
    if gga:
        # Merge speed from the latest valid RMC. We used to require an exact
        # GGA/RMC timestamp match, which dropped speed whenever the two
        # sentences crossed a second; a fresh RMC is close enough here.
        if rmc and utime.ticks_diff(utime.ticks_ms(), speed_ticks) <= 3000:
            speed = rmc.get('speed')
            if speed is not None and 0 <= speed <= 150:
                gga['speed'] = speed
        return gga
    return None
