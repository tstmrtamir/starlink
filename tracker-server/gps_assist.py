"""Build a short-lived GPS RTCM 1019 snapshot from NOAA CORS RINEX 2."""
import argparse
import datetime as dt
import gzip
import sys
import os
import time
from pathlib import Path
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tracker-device'))
import gpsnav
from gpsnav import crc24q

GPS_EPOCH = dt.datetime(1980, 1, 6)
GPS_UTC = 18  # seconds, update when a leap second is introduced


def records(text):
    lines = iter(text.splitlines())
    for line in lines:
        if 'END OF HEADER' in line:
            break
    for line in lines:
        if not line.strip():
            continue
        prn, y, m, d, h, minute, second = line[:22].split()
        toc = dt.datetime(2000 + int(y), int(m), int(d), int(h), int(minute), int(float(second)))
        rows = [line[22:]] + [next(lines)[3:] for _ in range(7)]
        values = [float(row[i:i+19].replace('D','E')) for row in rows
                  for i in range(0, len(row.rstrip()), 19) if row[i:i+19].strip()]
        if len(values) >= 28:
            yield int(prn), toc, values


def encode(prn, toc, v):
    return gpsnav.encode(prn, int((toc-GPS_EPOCH).total_seconds()) % 604800, v)


def build(text, utc):
    now = utc + dt.timedelta(seconds=GPS_UTC)
    best = {}
    for prn,toc,v in records(text):
        toe = GPS_EPOCH + dt.timedelta(weeks=v[21],seconds=v[11])
        tx = GPS_EPOCH + dt.timedelta(weeks=v[21],seconds=v[27])
        if (not 1 <= prn <= 32 or v[24] or int(v[26])%256 != v[3]
                or not 5100 < v[10] < 5200 or v[23] > 6144
                or abs((toc-toe).total_seconds()) > 60 or tx>now
                or not -7200 < (now-toe).total_seconds() < 6900):
            continue
        if prn not in best or best[prn][0] < tx:
            best[prn] = (tx,toe,encode(prn,toc,v))
    if len(best)<4:
        raise ValueError('Insufficient fresh healthy GPS records')
    expiry = min(x[1] for x in best.values()) + dt.timedelta(seconds=7200-GPS_UTC)
    return expiry, b''.join(best[k][2] for k in sorted(best))


def download(day):
    url = day.strftime('https://noaa-cors-pds.s3.amazonaws.com/rinex/%Y/%j/brdc%j0.%yn.gz')
    with urllib.request.urlopen(url, timeout=15) as response:
        return gzip.decompress(response.read()).decode('ascii')


def publish(output, utc, fetch=download):
    # NOAA rolls over at UTC midnight. Keep the previous day available
    # until the first new daily file has enough usable satellites.
    try:
        expiry, data = build(fetch(utc), utc)
    except (OSError, ValueError, EOFError):
        if utc.hour >= 2:
            raise
        expiry, data = build(fetch(utc - dt.timedelta(days=1)), utc)
    tmp = output.with_name(output.name + '.part')
    tmp.write_bytes(data)
    os.replace(tmp, output)
    return expiry, len(data)//67


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--nav',type=Path)
    parser.add_argument('--watch',action='store_true',help='Refresh every 15 minutes, retry failures in 2 minutes')
    args = parser.parse_args()
    if args.nav and args.watch:
        parser.error('Use --watch with live downloads only')
    while True:
        utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        try:
            expiry, count = publish(args.output, utc, (lambda day: args.nav.read_text('ascii')) if args.nav else download)
            print(count,'GPS frames, expires UTC',expiry, flush=True)
            delay = 900
        except (OSError, ValueError, EOFError, StopIteration, RuntimeError) as exc:
            if not args.watch:
                raise
            print('Snapshot unchanged:', exc, flush=True)
            delay = 120
        if not args.watch:
            break
        time.sleep(delay)
