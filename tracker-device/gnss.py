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
    Pin(Pin.GPIO7, Pin.OUT, Pin.PULL_DISABLE, 0)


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
    if kind == 'GGA' and len(f) >= 10:
        try:
            fix = int(f[6]) if f[6] else 0
            sats = int(f[7]) if f[7] else 0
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


NO_SIGNAL_ABORT_MS = 20000  # stop early if no satellite has been seen at all


def get_position(timeout_ms=1000, tick=None):
    """Block up to timeout_ms reading NMEA; return latest valid fix dict
    (with speed merged from RMC), or None if no valid fix yet."""
    if _uart is None:
        init()
    gga = None
    rmc = None
    fix_deadline = None
    end = utime.ticks_add(utime.ticks_ms(), timeout_ms)
    last_sat = utime.ticks_ms()  # last time any GGA reported sats > 0
    while utime.ticks_diff(end, utime.ticks_ms()) > 0:
        line = _read_line()
        if line:
            p = _parse(line)
            if p and p['type'] == 'GGA':
                sats = p.get('sats', 0)
                if sats and sats > 0:
                    last_sat = utime.ticks_ms()
                if p.get('fix', 0) >= 1 and p.get('lat') is not None \
                   and p.get('lon') is not None:
                    gga = p
                    if fix_deadline is None:
                        fix_deadline = utime.ticks_add(utime.ticks_ms(), 1500)
            elif p and p['type'] == 'RMC' and p.get('valid'):
                rmc = p
        if tick:
            tick()
        if fix_deadline is not None and utime.ticks_diff(fix_deadline, utime.ticks_ms()) <= 0:
            break
        # No satellite at all for a while (antenna blocked/disconnected): stop
        # early instead of burning the remaining timeout window.
        if gga is None and utime.ticks_diff(utime.ticks_ms(), last_sat) >= NO_SIGNAL_ABORT_MS:
            break
        utime.sleep_ms(10)
    if gga:
        # Merge speed from the latest valid RMC. We used to require an exact
        # GGA/RMC timestamp match, which dropped speed whenever the two
        # sentences crossed a second; a fresh RMC is close enough here.
        if rmc:
            gga['speed'] = rmc.get('speed')
        return gga
    return None
