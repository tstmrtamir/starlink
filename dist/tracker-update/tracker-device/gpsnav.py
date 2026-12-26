"""Shared RINEX 2 GPS to RTCM 1019 encoder."""
import math


def _lines(stream):
    tail = b''
    for _ in range(256):
        block = stream.read(2048)
        if not block:
            if tail:
                yield tail
            return
        parts = (tail + block).split(b'\n')
        tail = parts.pop()
        if len(tail) > 128:
            raise ValueError('invalid RINEX line')
        for line in parts:
            yield line
    raise ValueError('oversize RINEX')


def _records(stream, now, gps_time, pause):
    lines = _lines(stream)
    for _ in range(300):
        if b'END OF HEADER' in next(lines):
            break
    else:
        raise ValueError('missing navigation header')
    for line in lines:
        pause(2)
        head = line[:22].decode().split()
        t = [int(float(x)) for x in head[1:]]
        t[0] += 2000
        toc = gps_time(t) - 18
        if abs(now-toc) > 7260:
            for _ in range(7):
                next(lines)
            continue
        values = []
        for i in range(8):
            row = (line[22:] if i == 0 else next(lines)[3:]).decode().rstrip().replace('D','E')
            for j in range(0,len(row),19):
                field = row[j:j+19].strip()
                if field:
                    values.append(float(field))
        if len(values) >= 28:
            yield int(head[0]), toc, values


def convert(stream, now, gps_time, pause=lambda ms: None):
    best = {}
    for prn,toc,v in _records(stream, now, gps_time, pause):
        toe = int(v[21])*604800 + int(v[11])
        tx = int(v[21])*604800 + int(v[27])
        if (not 1 <= prn <= 32 or v[24] or int(v[26])%256 != v[3]
                or not 5100 < v[10] < 5200 or v[23] > 6144 or tx > now
                or not -7200 < now-toe < 6900):
            continue
        if abs(toc-toe) <= 60 and (prn not in best or tx > best[prn][0]):
            best[prn] = (tx,toc,v)
    frames = []
    for prn in sorted(best):
        pause(5)
        tx,toc,v = best[prn]
        frames.append(encode(prn,toc % 604800,v))
    return b''.join(frames)


def fetch(utc, now, gps_time, download):
    import uio
    import uzlib
    import utime
    year = utc[0]
    day = (now - gps_time((year,1,1,0,0,0)))//86400 + 1
    if utc[3] < 1:
        day -= 1
        if day == 0:
            year -= 1
            day = 366 if year%4 == 0 else 365
    url = 'https://noaa-cors-pds.s3.amazonaws.com/rinex/%d/%03d/brdc%03d0.%02dn.gz' % (year,day,day,year%100)
    blob = download(url, 120000)
    return convert(uzlib.DecompIO(uio.BytesIO(blob),31), now, gps_time, utime.sleep_ms)

def crc24q(data):
    crc = 0
    for byte in data:
        crc ^= byte << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1864CFB
    return crc


def encode(prn, seconds, v):
    af0,af1,af2,iode,crs,dn,m0,cuc,e,cus,sqrt_a,toe,cic,omega0,cis,i0,crc,w,rate,idot,code,week,pflag,ura,health,tgd,iodc,tx = v[:28]
    limits = (2.4,3.4,4.85,6.85,9.65,13.65,24,48,96,192,384,768,1536,3072,6144)
    accuracy = next(i for i,lim in enumerate(limits) if ura <= lim)
    # Negative widths denote signed fields. Angles are in semicircles.
    fields = [(12,1019),(6,prn),(10,week%1024),(4,accuracy),(2,code),
              (-14,idot/math.pi*2**43),(8,iode),(16,seconds/16),
              (-8,af2*2**55),(-16,af1*2**43),(-22,af0*2**31),(10,iodc),
              (-16,crs*32),(-16,dn/math.pi*2**43),(-32,m0/math.pi*2**31),
              (-16,cuc*2**29),(32,e*2**33),(-16,cus*2**29),(32,sqrt_a*2**19),
              (16,toe/16),(-16,cic*2**29),(-32,omega0/math.pi*2**31),
              (-16,cis*2**29),(-32,i0/math.pi*2**31),(-16,crc*32),
              (-32,w/math.pi*2**31),(-24,rate/math.pi*2**43),(-8,tgd*2**31),
              (6,health),(1,pflag),(1,int(len(v)>28 and v[28]>4))]
    bits = 0
    for width, value in fields:
        n = abs(width)
        x = round(value)
        if not (-(1<<(n-1)) <= x < 1<<(n-1) if width<0 else 0 <= x < 1<<n):
            raise ValueError('Invalid RTCM field')
        bits = (bits << n) | (x & ((1<<n)-1))
    packet = bytes([211,0,61]) + bits.to_bytes(61,'big')
    return packet + crc24q(packet).to_bytes(3,'big')


