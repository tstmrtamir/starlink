import datetime as dt
import pathlib
import sys
import types
import unittest
import tempfile
from unittest.mock import patch
import gps_assist as gps

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tracker-device'))
with patch.dict(sys.modules, utime=types.SimpleNamespace(sleep_ms=lambda n: None)):
    import orbits


class OrbitTests(unittest.TestCase):
    def test_refresh_uses_valid_cache_and_retries_damage(self):
        toc = dt.datetime(2026,12,21,12)
        v = [0]*29
        v[10],v[11],v[21] = 5153.5,129600,2450
        payload = b''.join(gps.encode(i,toc,v) for i in range(1,6))
        with tempfile.TemporaryDirectory() as tmp, patch.object(orbits,'FILE',tmp+'/cache'), \
             patch.object(orbits,'_memory',None), patch.object(orbits,'_checked',None), \
             patch.object(orbits,'_retry',0), patch.object(gps.gpsnav,'fetch',side_effect=[payload,payload[:-1],payload]) as get:
            for minute in (0,10,60,61,71):
                orbits.refresh('NOAA',(toc+dt.timedelta(minutes=minute)).timetuple())
                self.assertEqual(pathlib.Path(orbits.FILE).read_bytes(), payload)
            self.assertEqual(get.call_count,3)
            self.assertEqual(orbits._fresh(payload,orbits._gps_time((2026,12,21,14,0,0))),[])

    def test_crc_and_expiry(self):
        self.assertEqual(gps.crc24q(b'123456789'), 0xcde703)
        for toc in [dt.datetime(2026,12,21,12),dt.datetime(2028,3,5),dt.datetime(2038,1,3)]:
            seconds = int((toc-gps.GPS_EPOCH).total_seconds())
            self.assertEqual(orbits._gps_time(toc.timetuple()),seconds+18)
            v = [0]*29
            v[10], v[11], v[21] = 5153.5,seconds%604800,seconds//604800
            frame = gps.encode(4,toc,v)
            self.assertTrue(orbits._valid(frame,seconds-3600))
            self.assertTrue(orbits._valid(frame,seconds+7199))
            self.assertFalse(orbits._valid(frame,seconds+7200))
            self.assertFalse(orbits._valid(frame,seconds-7201))
            self.assertFalse(orbits._valid(frame[:-1]+bytes([frame[-1]^1]),seconds))
            v[24] = 1
            self.assertFalse(orbits._valid(gps.encode(4,toc,v),seconds))
