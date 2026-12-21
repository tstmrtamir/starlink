"""Host-side regression tests; no tracker or network access required."""
import importlib
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.modules['ujson'] = json
sys.modules['uos'] = os
for name in ('utime', 'sim', 'net', 'dataCall', 'modem', 'request', 'sms', 'pm'):
    sys.modules[name] = types.ModuleType(name)
machine = types.ModuleType('machine')
machine.Pin = type('Pin', (), {})
machine.UART = type('UART', (), {})
sys.modules['machine'] = machine
misc = types.ModuleType('misc')
misc.Power = type('Power', (), {})
misc.USB = type('USB', (), {})
sys.modules['misc'] = misc

import gnss
import store
import main
import led


def nmea(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return '$%s*%02X' % (body, checksum)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.BUF_FILE = os.path.join(self.tmp.name, 'buffer.txt')
        main._pulse_until = None
        main._home_read = False
        main._home_mcc = ''
        main._home_mnc = ''
        main._time_ready = False
        main._time_base_epoch = None
        main._time_base_ticks = None

    def tearDown(self):
        self.tmp.cleanup()

    def test_gnss_rejects_corrupt_or_incomplete_data(self):
        valid = nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        self.assertAlmostEqual(gnss._parse(valid)['lat'], 48.1173)
        self.assertIsNone(gnss._parse(valid[:-2] + '00'))
        self.assertIsNone(gnss._parse(nmea('GNGGA,123,4807.038,N,01131.000,E,X,08,1.0,545.4,M')))
        self.assertIsNone(gnss._parse(nmea('GNGGA,123,4807.038,N,,E,1,08,1.0,545.4,M'))['lon'])

    def test_roaming_is_online(self):
        main.net.getState = lambda: ([0], [5])
        main.dataCall.getInfo = lambda *args: (1, 0, [1])
        self.assertTrue(main.network_ok())

    def test_roaming_detected_via_registration_state(self):
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = lambda: (0, '428', '88', 7)
        main.net.operatorName = lambda: ('Mobicom', 'MBC', '428', '88')
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [5, 33, 658690, 7, 0, 0])
        ni = main.get_network_info()
        self.assertTrue(ni['roaming'])
        self.assertEqual(ni['home_mcc'], '428')
        self.assertEqual(ni['mcc'], '428')

    def test_roaming_detected_via_mcc_mnc_mismatch(self):
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = lambda: (0, '310', '410', 7)
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [1, 33, 658690, 7, 0, 0])
        ni = main.get_network_info()
        self.assertTrue(ni['roaming'])
        self.assertEqual(ni['mcc'], '310')
        self.assertEqual(ni['mnc'], '410')

    def test_home_network_is_not_roaming(self):
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = lambda: (0, '428', '88', 7)
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [1, 33, 658690, 7, 0, 0])
        ni = main.get_network_info()
        self.assertFalse(ni['roaming'])
        self.assertEqual((ni['home_mcc'], ni['home_mnc']), ('428', '88'))
        self.assertEqual((ni['mcc'], ni['mnc']), ('428', '88'))

    def test_operator_name_fallback_when_getnetmode_missing(self):
        def fail():
            raise Exception('no mode')
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = fail
        main.net.operatorName = lambda: ('Mobicom', 'MBC', '428', '88')
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [1, 33, 658690, 7, 0, 0])
        ni = main.get_network_info()
        self.assertFalse(ni['roaming'])
        self.assertEqual((ni['mcc'], ni['mnc']), ('428', '88'))

    def test_network_info_degrades_gracefully_when_apis_missing(self):
        def boom():
            raise Exception('unavailable')
        main.sim.getImsi = boom
        main.net.getNetMode = boom
        main.net.operatorName = boom
        main.net.getState = boom
        ni = main.get_network_info()
        self.assertFalse(ni['roaming'])
        self.assertEqual(ni['home_mcc'], '')
        self.assertEqual(ni['mcc'], '')

    def test_payload_includes_roaming_flag(self):
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = lambda: (0, '310', '410', 7)
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [5, 33, 658690, 7, 0, 0])
        main.net.csqQueryPoll = lambda: 31
        main.battery.get_voltage = lambda: 3900
        main.battery.get_level = lambda: 80
        pos = {'lat': 48.1, 'lon': 11.5, 'fix': 1, 'sats': 8, 'alt': 545.4, 'speed': 1.2}
        with patch.object(main, 'now_ts', lambda: None), \
             patch.object(main.seq, 'next_seq', lambda: 1):
            payload = main.build_payload('device', pos)
        self.assertEqual(payload['ro'], 1)
        self.assertEqual(payload['mc'], '310')
        self.assertEqual(payload['mn'], '410')

    def test_led_modes_do_not_restart_blink_when_unchanged(self):
        pin = types.SimpleNamespace(writes=[])
        pin.write = lambda value: pin.writes.append(value)
        with patch.object(led, '_pins', {'red': pin}), \
             patch.object(led, '_mode', {'red': led.SLOW}), \
             patch.object(led, '_last', {'red': 42}), \
             patch.object(led.utime, 'ticks_ms', lambda: 100, create=True):
            led.set('red', led.SLOW)
            self.assertEqual(led._last['red'], 42)
            self.assertEqual(pin.writes, [])

    def test_status_leds_follow_registration_usb_and_low_battery(self):
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', False), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.net, 'getState', lambda: ([0], [5]), create=True), \
             patch.object(main.battery, 'charge_status', lambda: 0), \
             patch.object(main.battery, 'get_level', lambda: 10):
            main.update_leds(True)
        self.assertIn(('yellow', led.SLOW), calls)
        self.assertIn(('red', led.FAST), calls)

    def test_leds_dark_on_battery_when_charging_only(self):
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.net, 'getState', lambda: ([0], [5]), create=True), \
             patch.object(main.battery, 'charge_status', lambda: 0), \
             patch.object(main.battery, 'get_level', lambda: 80):
            main.update_leds(True)
        self.assertIn(('yellow', led.OFF), calls)
        self.assertIn(('blue', led.OFF), calls)
        self.assertIn(('red', led.OFF), calls)

    def test_leds_show_charging_and_full(self):
        # charging (not full): red solid, network visible
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.net, 'getState', lambda: ([0], [5]), create=True), \
             patch.object(main.battery, 'charge_status', lambda: 1), \
             patch.object(main.battery, 'get_level', lambda: 60):
            main.update_leds(True)
        self.assertIn(('red', led.ON), calls)
        self.assertIn(('yellow', led.SLOW), calls)
        # full: red slow
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.net, 'getState', lambda: ([0], [5]), create=True), \
             patch.object(main.battery, 'charge_status', lambda: 1), \
             patch.object(main.battery, 'get_level', lambda: 100):
            main.update_leds(True)
        self.assertIn(('red', led.SLOW), calls)

    def test_low_battery_warning_visible_on_battery(self):
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.net, 'getState', lambda: ([0], [5]), create=True), \
             patch.object(main.battery, 'charge_status', lambda: 0), \
             patch.object(main.battery, 'get_level', lambda: 10):
            main.update_leds(True)
        self.assertIn(('red', led.FAST), calls)

    def test_pulse_alive_blinks_yellow_on_battery(self):
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: 100, create=True), \
             patch.object(main.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.battery, 'charge_status', lambda: 0):
            main.pulse_alive()
        self.assertIn(('yellow', led.ON), calls)
        self.assertIsNotNone(main._pulse_until)

    def test_pulse_alive_turns_off_after_duration(self):
        clock = [100]
        calls = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.config, 'LEDS_CHARGING_ONLY', True), \
             patch.object(main.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(main.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(main.led, 'update', lambda: None), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.battery, 'charge_status', lambda: 0), \
             patch.object(main.battery, 'get_level', lambda: 80):
            main.pulse_alive()
            calls.clear()
            clock[0] = 100 + main.PULSE_MS
            main.update_leds(False)
        self.assertIn(('yellow', led.OFF), calls)

    def test_epoch_to_utc(self):
        self.assertEqual(main._epoch_to_utc(0), (1970, 1, 1, 0, 0, 0))
        self.assertEqual(main._epoch_to_utc(86400), (1970, 1, 2, 0, 0, 0))
        self.assertEqual(main._epoch_to_utc(946684800), (2000, 1, 1, 0, 0, 0))

    def test_sync_time_falls_back_to_nitz(self):
        with patch.object(main.net, 'nitzTime', lambda: ('26/12/21 12:57:18 +32 0', 1735689600, 0), create=True), \
             patch.object(main.utime, 'ticks_ms', lambda: 5000, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a, b: a - b, create=True):
            self.assertTrue(main.sync_time())
            self.assertTrue(main._time_ready)
            self.assertEqual(main.now_ts(), '20250101000000')

    def test_gnss_merges_speed_from_rmc_without_exact_time_match(self):
        clock = [0]
        gga = nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        rmc = nmea('GNRMC,124,A,4807.038,N,01131.000,E,1.5,0.0,010120,,,A')
        with patch.object(gnss, '_uart', object()), \
             patch.object(gnss, '_read_line', side_effect=[gga, rmc] + [None] * 200), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            result = gnss.get_position(120000)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result['speed'], 1.5)

    def test_seq_persists_periodically(self):
        seqmod = main.seq
        seqmod.SEQ_FILE = os.path.join(self.tmp.name, 'seq.txt')
        seqmod._seq = None
        try:
            os.remove(seqmod.SEQ_FILE)
        except OSError:
            pass
        every = seqmod._SEQ_PERSIST_EVERY
        vals = [seqmod.next_seq() for _ in range(every + 2)]
        self.assertEqual(vals, list(range(1, every + 3)))
        with open(seqmod.SEQ_FILE) as f:
            persisted = int(f.read().strip())
        self.assertEqual(persisted, every)

    def test_sleep_between_cycles_chunks_to_feed_watchdog(self):
        sleeps = []
        feeds = []
        with patch.object(main.config, 'LEDS_ENABLED', False), \
             patch.object(main.utime, 'sleep_ms', lambda ms: sleeps.append(ms), create=True), \
             patch.object(main, '_feed_wdt', lambda: feeds.append(True)):
            main.sleep_between_cycles(150000)
        self.assertEqual(sleeps, [60000, 60000, 30000])
        self.assertEqual(feeds, [True, True, True])

    def test_sleep_turns_all_leds_off_and_waits_once(self):
        calls = []
        sleeps = []
        with patch.object(main.config, 'LEDS_ENABLED', True), \
             patch.object(main.led, 'set', lambda name, mode: calls.append((name, mode))), \
             patch.object(main.utime, 'sleep_ms', lambda ms: sleeps.append(ms), create=True):
            main.sleep_between_cycles(60000)
        self.assertEqual(calls, [('red', led.OFF), ('yellow', led.OFF), ('blue', led.OFF)])
        self.assertEqual(sleeps, [60000])

    def test_mongolian_sms_number_formats(self):
        with patch.object(main.config, 'SMS_ALLOWED_SENDERS', ('80070909', '88889131')):
            for number in ('80070909', '+97680070909', '97680070909', '0097680070909', '+976 8888-9131'):
                self.assertTrue(main.sms_sender_allowed(number), number)
            for number in ('+197680070909', '+97680070908', '12380070909', '', None, '+976+80070909'):
                self.assertFalse(main.sms_sender_allowed(number), number)

    def test_corrupt_queue_is_not_silently_acknowledged(self):
        with open(store.BUF_FILE, 'w') as f:
            f.write('bad-json\n{"id":1}\n')
        with self.assertRaises(ValueError):
            store.read_bulk(2)
        self.assertEqual(store.count(), 2)

    def test_queue_recovers_previous_file(self):
        store.append({'id': 1})
        os.rename(store.BUF_FILE, store.BUF_FILE + '.bak')
        self.assertEqual(store.read_bulk(2), [{'id': 1}])
        store.append({'id': 2})
        store.remove(1)
        self.assertEqual(store.read_bulk(2), [{'id': 2}])

    def test_full_queue_does_not_drop_oldest(self):
        old = store.MAX_ENTRIES
        try:
            store.MAX_ENTRIES = 1
            store.append({'id': 1})
            with self.assertRaises(OSError):
                store.append({'id': 2})
            self.assertEqual(store.read_bulk(2), [{'id': 1}])
        finally:
            store.MAX_ENTRIES = old

    def test_http_response_closed_even_on_error_status(self):
        response = types.SimpleNamespace(status_code=500, closed=False)
        response.close = lambda: setattr(response, 'closed', True)
        main.request.post = lambda *a, **kw: response
        self.assertFalse(main.report({'id': 'test'}))
        self.assertTrue(response.closed)

    def test_flush_sends_individual_records_and_stops_on_failure(self):
        store.append({'id': 1})
        store.append({'id': 2})
        calls = []
        def send(record):
            calls.append(record)
            return record['id'] == 1
        with patch.object(main, 'network_ok', lambda: True), patch.object(main, 'report', send):
            main.flush_buffer()
        self.assertEqual(calls, [{'id': 1}, {'id': 2}])
        self.assertEqual(store.read_bulk(2), [{'id': 2}])

    def test_gnss_returns_soon_after_valid_fix(self):
        clock = [0]
        sentence = nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        with patch.object(gnss, '_uart', object()), \
             patch.object(gnss, '_read_line', side_effect=[sentence] + [None] * 200), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            result = gnss.get_position(120000)
        self.assertIsNotNone(result)
        self.assertLess(clock[0], 2000)

    def test_gnss_aborts_early_when_no_satellite_seen(self):
        clock = [0]
        with patch.object(gnss, '_uart', object()), \
             patch.object(gnss, '_read_line', lambda: None), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            result = gnss.get_position(120000)
        self.assertIsNone(result)
        self.assertLess(clock[0], gnss.NO_SIGNAL_ABORT_MS + 100)

    def test_failed_sms_report_is_buffered_without_password(self):
        with patch.object(main.config, 'SMS_COMMANDS_ENABLED', True), \
             patch.object(main.config, 'SMS_ALLOWED_SENDERS', ('+15550000000',)), \
             patch.object(main.config, 'ADMIN_PASSWORD', 'correct-horse-battery'), \
             patch.object(main.sms, 'searchTextMsg', lambda index: ('+15550000000', 'REBOOT wrong-secret', 19), create=True), \
             patch.object(main.sms, 'sendTextMsg', lambda *args: None, create=True), \
             patch.object(main.sms, 'deleteMsg', lambda index: None, create=True), \
             patch.object(main, 'network_ok', lambda: True), \
             patch.object(main, 'report', lambda payload: False), \
             patch.object(main, 'now_ts', lambda: None), \
             patch.object(main, 'get_device_id', lambda: 'device'):
            main.sms_callback((0, 1, 0))
        self.assertEqual(store.read_bulk(1)[0]['tx'], 'REBOOT')

    def test_reboot_requires_allowed_sender_and_matching_pin(self):
        restarts = []
        message = ['REBOOT 5678']
        sender = ['+97680070909']
        with patch.object(main.config, 'SMS_COMMANDS_ENABLED', True), \
             patch.object(main.config, 'SMS_ALLOWED_SENDERS', ('80070909',)), \
             patch.object(main.config, 'ADMIN_PASSWORD', '5678'), \
             patch.object(main.sms, 'searchTextMsg', lambda index: (sender[0], message[0], len(message[0])), create=True), \
             patch.object(main.sms, 'sendTextMsg', lambda *args: None, create=True), \
             patch.object(main.sms, 'deleteMsg', lambda index: None, create=True), \
             patch.object(main.Power, 'powerRestart', lambda: restarts.append(True), create=True), \
             patch.object(main, 'network_ok', lambda: True), \
             patch.object(main, 'report', lambda payload: True), \
             patch.object(main, 'now_ts', lambda: None), \
             patch.object(main, 'get_device_id', lambda: 'device'):
            main.sms_callback((0, 1, 0))
            message[0] = 'REBOOT 0000'
            main.sms_callback((0, 2, 0))
            message[0] = 'REBOOT 5678'
            sender[0] = '+97699999999'
            main.sms_callback((0, 3, 0))
        self.assertEqual(restarts, [True])


if __name__ == '__main__':
    unittest.main()
