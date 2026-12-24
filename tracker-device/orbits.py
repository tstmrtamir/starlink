"""GPS-only RTCM 1019 assistance. UTC and a fresh snapshot are required."""
import utime

FILE = '/usr/gps.rtcm'
_memory = None
_checked = None
_retry = 0


def _gps_time(t):
    # Days from 1980-01-06. Valid for 1981..2099. GPS-UTC is 18 s in 2026.
    y, m, d, h, minute, s = t[:6]
    if not 2025 <= y <= 2099:
        raise ValueError('UTC unavailable')
    days = (y-1980)*365 + (y-1977)//4 - 5
    days += (0,31,59,90,120,151,181,212,243,273,304,334)[m-1] + d-1
    if m > 2 and y % 4 == 0:
        days += 1
    return days*86400 + h*3600 + minute*60 + s + 18


def _valid(frame, now):
    if len(frame) != 67 or frame[:4] != b'\xd3\x00\x3d\x3f' or frame[4] >> 4 != 11:
        return False
    prn = ((frame[4] & 15) << 2) | (frame[5] >> 6)
    week = ((frame[5] & 63) << 4) | (frame[6] >> 4)
    toe = ((frame[39] << 8) | frame[40]) * 16
    if not 1 <= prn <= 32 or frame[63] >> 2 or toe >= 604800:
        return False
    age = (now - week*604800 - toe) % (1024*604800)
    if 7200 <= age <= 1024*604800-7200:
        return False
    crc = 0
    for b in frame:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1864cfb
    return crc == 0


def _fresh(data, now):
    if len(data) % 67 or len(data) > 2144:
        return []
    return [data[i:i+67] for i in range(0,len(data),67)
            if _valid(data[i:i+67], now)]


def inject(uart, utc):
    now = _gps_time(utc)
    data = _memory
    if not data:
        with open(FILE, 'rb') as f:
            data = f.read(2145)
    frames = _fresh(data, now)
    if not frames:
        print('[aid] no current GPS orbits')
        return
    for i in range(0,len(frames),4):
        utime.sleep_ms(100)
        chunk = b''.join(frames[i:i+4])
        if uart.write(chunk) != len(chunk):
            raise OSError('partial RTCM write')
    print('[aid] GPS frames sent', len(frames))


def _download(url, limit):
    import request
    resp = request.get(url, timeout=30 if limit > 2144 else 10)
    try:
        if resp.status_code != 200:
            raise OSError('GPS feed HTTP %s' % resp.status_code)
        parts = []
        size = 0
        content = resp.content
        if isinstance(content, (bytes, bytearray, str)):
            content = [content]
        for chunk in content:
            if isinstance(chunk, str):
                chunk = chunk.encode()
            size += len(chunk)
            if size > limit:
                raise ValueError('GPS feed too large')
            parts.append(chunk)
        return b''.join(parts)
    finally:
        resp.close()


def refresh(url, utc):
    # A short retry after a failed request, then two checks per hour.
    global _memory, _checked, _retry
    if not url or (url != 'NOAA' and not url.startswith('https://')) or not utc:
        return
    now = _gps_time(utc)
    if _checked is not None and 0 <= now - _checked < _retry:
        return
    _checked = now
    _retry = 600 if url == 'NOAA' else 120
    if url == 'NOAA':
        import gpsnav
        data = gpsnav.fetch(utc, now, _gps_time, _download)
    else:
        data = _download(url, 2144)
    if data:
        frames = _fresh(data, now)
        if len(frames) < 4 or len(frames)*67 != len(data):
            return
        satellites = set(((f[4] & 15) << 2) | (f[5] >> 6) for f in frames)
        if len(satellites) != len(frames):
            return
        _retry = 3600 if url == 'NOAA' else 1800
        if data == _memory:
            return
        _memory = data
        # Flash is limited. Keep one small snapshot across restarts. A partial
        # write is rejected by frame lengths and CRC on the next boot.
        try:
            with open(FILE, 'rb') as f:
                if data == f.read(2145):
                    return
        except OSError:
            pass
        with open(FILE, 'wb') as f:
            f.write(data)
        print('[aid] cached GPS frames', len(frames))
