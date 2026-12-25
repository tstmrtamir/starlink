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
import aid_trial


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
        main._last_fix = None
        main._upload_errors = 0
        main._last_network_attempt = None
        main._sleep_on_battery = None
        main.battery._last_check = None
        main.battery.millivolts = 0

    def tearDown(self):
        self.tmp.cleanup()

    def test_assistance_cache_and_utc_guard(self):
        path = os.path.join(self.tmp.name, 'hint')
        packets = []
        def write(data):
            packets.append(data)
            return len(data)
        uart = types.SimpleNamespace(write=write)
        with patch.object(main, '_HINT_FILE', path), patch.object(main, '_hint_saved', None), \
             patch.object(main.utime, 'localtime', return_value=(2026,12,21,8,5,3), create=True), \
             patch.object(main.utime, 'mktime', return_value=2000, create=True) as clock, \
             patch.object(main.utime, 'sleep_ms', create=True):
            main._assist(uart)
            self.assertFalse(packets)
            main._time_ready = True
            main._save_hint(dict(lat=47.5, lon=106.25))
            clock.return_value = 2200
            main._save_hint(dict(lat=49, lon=110))
            main._assist(uart)
            self.assertEqual(packets[-1], gnss._position(47.5,106.25))
            for when in (1999, 3801):
                clock.return_value = when
                main._assist(uart)
                self.assertTrue(packets[-1].startswith(b'$AIDTIME'))
            with open(path, 'w') as f:
                f.write('[2000,')
            main._assist(uart)
            self.assertEqual(len(packets), 5)

    def test_factory_aid_packets(self):
        self.assertEqual(aid_trial._time((2026,12,21,8,5,3)),
                         b'$AIDTIME,2026,12,21,8,5,3,0*7D\r\n')
        self.assertEqual(aid_trial._position(47.5,106.25),
                         b'$AIDPOS,4730.000000,N,10615.000000,E,0.0,*16\r\n')
        self.assertEqual(aid_trial._position(-12.999999999,-9.5),
                         b'$AIDPOS,1300.000000,S,00930.000000,W,0.0,*12\r\n')
        for lat in (91, float('nan')):
            with self.assertRaises(ValueError):
                aid_trial._position(lat, 0)

    def test_aid_trial_modes_and_failed_write_cleanup(self):
        ntp = types.SimpleNamespace(settime=lambda: 0)
        with patch.dict(sys.modules, {'ntptime':ntp}), \
             patch.multiple(gnss.utime, create=True, ticks_ms=lambda:0,
                            ticks_diff=lambda a,b:a-b, sleep_ms=lambda ms:None,
                            localtime=lambda:(2026,12,21,8,5,3), setTimeZone=lambda z:0), \
             patch.object(gnss, 'init'), patch.object(gnss, 'power_off') as off, \
             patch.object(gnss, 'get_position', return_value=None), \
             patch.object(gnss, '_uart') as uart:
            uart.write.side_effect = len
            aid_trial.run(False)
            uart.write.assert_not_called()
            aid_trial.run(True)
            self.assertEqual(uart.write.call_count, 1)
            aid_trial.run(True, (47.5,106.25))
            self.assertEqual(uart.write.call_count, 3)
            uart.write.side_effect = lambda data: 0
            with self.assertRaises(OSError):
                aid_trial.run(True)
            self.assertEqual(off.call_count, 4)

    def test_gnss_rejects_corrupt_or_incomplete_data(self):
        valid = nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        self.assertAlmostEqual(gnss._parse(valid)['lat'], 48.1173)
        self.assertIsNone(gnss._parse(valid[:-2] + '00'))
        self.assertIsNone(gnss._parse(nmea('GNGGA,123,4807.038,N,01131.000,E,X,08,1.0,545.4,M')))
        self.assertIsNone(gnss._parse(nmea('GNGGA,123,4807.038,N,,E,1,08,1.0,545.4,M'))['lon'])

    def test_stalled_session_recovers_once_until_server_responds(self):
        with patch.object(main.httpka, 'post', side_effect=OSError('timeout')) as post, \
             patch.object(main.net, 'getState', return_value=([0],[5]), create=True), \
             patch.object(main.dataCall, 'getInfo', return_value=(1,0,[1]), create=True), \
             patch.object(main.dataCall, 'activate', return_value=0, create=True) as up, \
             patch.object(main.dataCall, 'deactivate', return_value=0, create=True) as down, \
             patch.object(main.utime, 'ticks_ms', return_value=0, create=True) as clock, \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True):
            for _ in range(2):
                self.assertFalse(main.report({}))
            main.report({}, 'https://example.com/other')
            main.maintain_network()
            down.assert_not_called()
            for _ in range(6):
                main.report({})
                clock.return_value += 65000
                main.maintain_network()
            down.assert_called_once_with(main.config.PDP_PROFILE)
            up.assert_called_once_with(main.config.PDP_PROFILE)
            post.side_effect = None
            post.return_value = 500
            for _ in range(4):
                self.assertFalse(main.report({}))
                main.maintain_network()
            self.assertEqual(main._upload_errors, 0)
            self.assertEqual(down.call_count, 1)

    def test_border_registration_loss_then_home(self):
        with patch.object(main.net, 'getState', return_value=([0],[2]), create=True) as state, \
             patch.object(main.dataCall, 'getInfo', return_value=(1,0,[0]), create=True) as info, \
             patch.object(main.dataCall, 'activate', return_value=0, create=True) as up, \
             patch.object(main.dataCall, 'deactivate', create=True) as down, \
             patch.object(main.utime, 'ticks_ms', return_value=1000, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True):
            self.assertFalse(main.maintain_network())
            up.assert_not_called()
            state.return_value = ([0],[1])
            self.assertFalse(main.maintain_network())
            self.assertFalse(main.maintain_network())
            up.assert_called_once_with(main.config.PDP_PROFILE)
            down.assert_not_called()
            info.return_value = (1,0,[1])
            self.assertTrue(main.maintain_network())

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
        main.net.getState = lambda: ([], [0])
        ni = main.get_network_info()
        self.assertTrue(ni['roaming'])
        self.assertEqual(ni['mcc'], '310')
        self.assertEqual(ni['mnc'], '410')

    def test_three_digit_home_mnc(self):
        main.sim.getImsi = lambda: '310260123456789'
        main.net.getNetMode = lambda: (0, '310', '260', 7)
        main.net.getState = lambda: ([], [1])
        self.assertFalse(main.get_network_info()['roaming'])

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

    def test_battery_curve(self):
        level = main.battery.get_level
        for mv, expected in ((0, 0), (3400, 0), (3585, 10), (3600, 12),
                             (3761, 50), (4151, 90), (4199, 99), (4200, 100),
                             (4300, 100)):
            self.assertEqual(level(mv), expected)
        for mv in range(3300, 4300):
            self.assertLessEqual(level(mv), level(mv + 1))

    def test_battery_rejects_outliers_and_handles_failure(self):
        with patch.object(main.Power, 'getVbatt', create=True,
                          side_effect=[3900, 3100, 3910, 4200, 3890, OSError()]):
            self.assertEqual(main.battery.get_voltage(), 3900)
            self.assertEqual(main.battery.get_level(), 0)

    def test_bad_samples_do_not_create_false_low_voltage(self):
        with patch.object(main.Power, 'getVbatt', create=True,
                          side_effect=[0,-1,3800,3810,3790,0,0,0,3300,3310]):
            self.assertEqual(main.battery.get_voltage(), 3800)
            self.assertFalse(main.battery.critical())

    def test_critical_boot_stops_before_starting_radio_work_even_on_usb(self):
        with patch.object(main.battery, 'charge_status', return_value=1), \
             patch.object(main.battery, 'get_voltage', side_effect=[3400,3399,3380]), \
             patch.object(main.utime, 'ticks_ms', return_value=0, create=True), \
             patch.object(main.utime, 'sleep_ms', create=True) as sleep, \
             patch.object(main, '_init_watchdog') as init, patch.object(gnss, 'init') as gps, \
             patch.object(gnss, 'power_off') as off, patch.object(main, 'wait_network') as netwait, \
             patch.object(main.Power, 'powerDown', side_effect=SystemExit, create=True):
            with self.assertRaises(SystemExit):
                main.main()
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1000,1000])
            off.assert_called_once()
            init.assert_not_called()
            gps.assert_not_called()
            netwait.assert_not_called()

    def test_voltage_recheck_ignores_sag_and_missing_read(self):
        with patch.object(main.battery, 'get_voltage', side_effect=[3390,3401,3300,0,3380,3380,3350]) as mv, \
             patch.object(main.utime, 'ticks_ms', side_effect=[0,14999,15000,30000], create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True), \
             patch.object(main.utime, 'sleep_ms', create=True), patch.object(main, '_wdt', None), \
             patch.object(main.config, 'LEDS_ENABLED', False), patch.object(main, '_shutdown') as stop:
            main.battery.check(stop, True)
            main._gnss_tick()
            self.assertEqual(mv.call_count, 2)
            main._gnss_tick()
            stop.assert_not_called()
            main._gnss_tick()
            stop.assert_called_once()

    def test_shutdown_retries_without_reboot(self):
        timer = types.SimpleNamespace(stop=lambda: 0)
        with patch.object(main, '_wdt', timer), patch.object(gnss, 'power_off', side_effect=OSError), \
             patch.object(main.utime, 'sleep_ms', create=True) as sleep, \
             patch.object(main.Power, 'powerDown', side_effect=[OSError(),None,SystemExit], create=True), \
             patch.object(main.Power, 'powerRestart', create=True) as reboot:
            with self.assertRaises(SystemExit):
                main._shutdown()
            self.assertIsNone(main._wdt)
            self.assertEqual(sleep.call_count, 2)
            reboot.assert_not_called()

    def test_payload_includes_roaming_flag(self):
        main.sim.getImsi = lambda: '428880123456789'
        main.net.getNetMode = lambda: (0, '310', '410', 7)
        main.net.getState = lambda: ([0, 0, 0, 0, 0, 0], [5, 33, 658690, 7, 0, 0])
        main.net.csqQueryPoll = lambda: 31
        pos = {'lat': 48.1, 'lon': 11.5, 'fix': 1, 'sats': 8, 'alt': 545.4, 'speed': 1.2}
        with patch.object(main, 'now_ts', lambda: None), \
             patch.object(main.battery, 'get_voltage', return_value=3900) as voltage, \
             patch.object(main.seq, 'next_seq', lambda: 1):
            payload = main.build_payload('device', pos)
        voltage.assert_called_once_with()
        self.assertEqual((payload['bv'], payload['bt']), ('3.90', 66))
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

    def test_sleep_policy_stays_awake_while_charging(self):
        calls = []
        with patch.object(main.pm, 'autosleep', lambda flag: calls.append(flag), create=True), \
             patch.object(main.battery, 'charge_status', return_value=1):
            main._sleep_on_battery = None
            main._apply_sleep_policy()   # USB present -> stay awake
            main._apply_sleep_policy()   # unchanged -> no repeat
        self.assertEqual(calls, [0])
        calls = []
        with patch.object(main.pm, 'autosleep', lambda flag: calls.append(flag), create=True), \
             patch.object(main.battery, 'charge_status', return_value=0):
            main._sleep_on_battery = None
            main._apply_sleep_policy()   # on battery -> auto-sleep
        self.assertEqual(calls, [1])

    def test_sleep_between_cycles_wakes_on_usb_plug(self):
        slept = []
        with patch.object(main.config, 'LEDS_ENABLED', False), \
             patch.object(main.utime, 'sleep_ms', lambda ms: slept.append(ms), create=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main.battery, 'charge_status', return_value=1):
            main._sleep_on_battery = True
            main.sleep_between_cycles(600000)
        self.assertEqual(slept, [60000])   # one 60s chunk, then break on USB

    def test_sleep_between_cycles_sleeps_through_on_battery(self):
        slept = []
        with patch.object(main.config, 'LEDS_ENABLED', False), \
             patch.object(main.utime, 'sleep_ms', lambda ms: slept.append(ms), create=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main.battery, 'charge_status', return_value=0):
            main._sleep_on_battery = True
            main.sleep_between_cycles(120000)
        self.assertEqual(slept, [60000, 60000])   # both chunks, no break on battery

    def test_arm_heartbeat_extends_when_stationary(self):
        with patch.object(main.config, 'HEARTBEAT_INTERVAL_S', 300, create=True), \
             patch.object(main.config, 'HEARTBEAT_PARKED_INTERVAL_S', 900, create=True), \
             patch.object(main.utime, 'ticks_add', lambda now, ms: now + ms, create=True):
            main._stationary = False
            main._arm_heartbeat(1000)
            self.assertEqual(main._heartbeat_at, 301000)   # moving -> 5 min
            main._stationary = True
            main._arm_heartbeat(2000)
            self.assertEqual(main._heartbeat_at, 902000)   # parked -> 15 min

    def test_leds_show_charging_and_full(self):
        # charging and full: the discrete red LED stays off (charge state is on the
        # big RGB LED, driven by charging.py). Only the network LED is visible.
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
        self.assertIn(('red', led.OFF), calls)
        self.assertIn(('yellow', led.SLOW), calls)
        # full: red still off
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
        self.assertIn(('red', led.OFF), calls)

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
        with patch.object(gnss, '_uart', types.SimpleNamespace(any=lambda: 0)), \
             patch.object(gnss, '_read_line', side_effect=[gga, rmc] + [None] * 200), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            result = gnss.get_position(120000)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result['speed'], 1.5)

    def test_flush_buffer_batches_into_one_post(self):
        batch = [{'sq': 1}, {'sq': 2}, {'sq': 3}]
        with patch.object(main.store, 'read_bulk', return_value=batch), \
             patch.object(main.store, 'remove') as remove, \
             patch.object(main.store, 'count', return_value=0), \
             patch.object(main, 'network_ok', return_value=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main, 'report', return_value=True) as report:
            main.flush_buffer()
        report.assert_called_once_with(batch)   # one POST, the whole array
        remove.assert_called_once_with(3)       # remove the whole batch

    def test_flush_buffer_keeps_queue_on_server_error(self):
        batch = [{'sq': 1}, {'sq': 2}]
        with patch.object(main.store, 'read_bulk', return_value=batch), \
             patch.object(main.store, 'remove') as remove, \
             patch.object(main, 'network_ok', return_value=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main, 'report', return_value=False):
            main.flush_buffer()
        remove.assert_not_called()   # atomic: nothing removed on failure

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
        with open(seqmod.SEQ_FILE + '.end') as f:
            persisted = int(f.read().strip())
        self.assertEqual(persisted, 2 * every)
        seqmod._seq = None
        self.assertEqual(seqmod.next_seq(), 2 * every + 1)

    def test_sequence_migrates_and_wraps(self):
        path = os.path.join(self.tmp.name, 'seq.txt')
        with patch.object(main.seq, 'SEQ_FILE', path), patch.object(main.seq, '_seq', None):
            with open(path, 'w') as f:
                f.write('9980')
            self.assertEqual([main.seq.next_seq() for _ in range(11)], list(range(9990, 10000)) + [1])
            main.seq._seq = None
            self.assertEqual(main.seq.next_seq(), 11)

    def test_driver_trip_with_indoor_loss_and_stationary_stop(self):
        events, sleeps = [], []
        published = []
        clock = [0]
        def flush():
            events.append('flush')
            clock[0] += 25000 if len(sleeps) < 2 else 0
        class StopLoop(BaseException):
            pass
        def sleep(ms):
            sleeps.append(ms)
            if len(sleeps) == 10:
                raise StopLoop
        stopped = dict(lat=47, lon=106, sats=8)
        fixes = iter([None, dict(stopped, speed=25), dict(stopped, speed=2),
                      None, None, None, stopped, stopped, stopped, stopped])
        starts = []
        def acquire(timeout, tick, assist):
            starts.append(assist is not None)
            events.append(timeout)
            return next(fixes)
        with patch.multiple(main, wait_network=lambda: True, init_sms=lambda: None,
                            get_device_id=lambda: 'test', build_restart_payload=lambda _: {'rs':1},
                            maintain_network=lambda: True, network_ok=lambda: True,
                            report=lambda p, url=None: True, _time_ready=True, _save_hint=lambda p: None,
                            sleep_with_leds=lambda ms: None,
                            flush_buffer=flush,
                            build_payload=lambda dev,p: published.append(p) or {}, sleep_between_cycles=sleep), \
             patch.multiple(gnss, init=lambda: None, power_on=lambda: events.append('on'),
                            power_off=lambda: events.append('off'), get_position=acquire), \
             patch.object(main.config, 'LEDS_ENABLED', False), \
             patch.object(main.pm, 'autosleep', create=True), \
             patch.object(main, '_heartbeat_at', None), patch.object(main, '_stationary', False), \
             patch.object(main.utime, 'ticks_add', lambda a,b: a+b, create=True), \
             patch.object(main.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b: a-b, create=True):
            with self.assertRaises(StopLoop):
                main.main()
        self.assertEqual(published, [dict(stopped, speed=25)])
        self.assertEqual(starts, [True,True,False,False,True,True,True,False,False,False])
        self.assertEqual(events, [180000,'off','flush','on',180000,120000,'flush']
                         + [120000,'off','flush','on']*3
                         + [120000,'flush']*3 + [120000,'off','flush'])
        self.assertEqual(sleeps, [5000,15000,30000,30000,60000,60000,30000,30000,30000,60000])

    def test_heartbeat_waits_for_gps_fix_or_timeout(self):
        class StopLoop(BaseException):
            pass

        for fix in (None, dict(lat=47, lon=106, sats=8, speed=2)):
            with self.subTest(fix=bool(fix)):
                clock = [0]
                events = []

                def acquire(timeout, tick, assist):
                    if clock[0] == 0:
                        clock[0] = 180000
                        tick()
                        return None
                    # The normal five-minute deadline falls inside this search.
                    for t in (299990, 300000, 300010, 310000):
                        clock[0] = t
                        tick()
                    events.append('end search')
                    return fix

                def send(payload, url=None):
                    if payload.get('hb'):
                        events.append('heartbeat')
                        clock[0] += 30000  # slow HTTP response
                    elif 'sq' in payload:
                        events.append('gps')
                    return True

                def sleep(ms):
                    if clock[0] >= 310000:
                        raise StopLoop
                    clock[0] += ms

                with patch.multiple(main, wait_network=lambda: None, init_sms=lambda: None,
                                    get_device_id=lambda: 'test', build_restart_payload=lambda _: {'rs':1},
                                    maintain_network=lambda: True, network_ok=lambda: True,
                                    report=send, _time_ready=True, now_ts=lambda: None, _save_hint=lambda p: None,
                                    _heartbeat_at=None, _stationary=False, _last_fix=None,
                                    sleep_with_leds=sleep, sleep_between_cycles=sleep, flush_buffer=lambda: None,
                                    build_payload=lambda *a: {'sq':1},
                                    _scan_wifi=lambda: events.append('scan') or []), \
                     patch.multiple(gnss, init=lambda: None, power_on=lambda: None,
                                    power_off=lambda: None, get_position=acquire), \
                     patch.multiple(main.config, create=True, LEDS_ENABLED=False, GPS_ORBITS_ENABLED=False,
                                    HEARTBEAT_INTERVAL_S=300, HEARTBEAT_URL='https://example.com/status',
                                    HEARTBEAT_WIFI_ENABLED=True), \
                     patch.object(main.net, 'csqQueryPoll', return_value=25, create=True), \
                     patch.object(main.pm, 'autosleep', create=True), \
                     patch.object(main.utime, 'ticks_ms', lambda: clock[0], create=True), \
                     patch.object(main.utime, 'ticks_add', lambda a,b: a+b, create=True), \
                     patch.object(main.utime, 'ticks_diff', lambda a,b: a-b, create=True):
                    with self.assertRaises(StopLoop):
                        main.main()
                    self.assertEqual(main._heartbeat_at, 610000)
                self.assertEqual(events, ['end search'] + (['gps'] if fix else []) + ['scan','heartbeat'])

    def test_wifi_top_five_unique(self):
        rows = [('02:00:00:00:00:0%d' % i, -80+i) for i in range(7)]
        rows.extend([('02-00-00-00-00-01', -30), ('bad', -20),
                     ('FF:FF:FF:FF:FF:FF', -10), ('00:00:00:00:00:00', -10)])
        result = main._strongest_wifi(rows)
        self.assertEqual(result, ['02:00:00:00:00:01;-30', '02:00:00:00:00:06;-74',
                                  '02:00:00:00:00:05;-75', '02:00:00:00:00:04;-76',
                                  '02:00:00:00:00:03;-77'])

    def test_wifi_cleanup_on_failure(self):
        calls = []
        def fail():
            raise OSError('scanner busy')
        scanner = types.SimpleNamespace(getState=lambda: False, start=fail,
                   control=lambda i: calls.append(i) or 0, getCfgParam=lambda: (6,1,10,0),
                   setCfgParam=lambda *a: calls.append(a) or 0)
        with patch.dict(sys.modules, wifiScan=scanner), self.assertRaises(OSError):
            main._scan_wifi()
        self.assertEqual(calls, [1,(12,3,30,1),(6,1,10,0),0])

    def test_five_minute_wifi_heartbeat_while_moving(self):
        clock = [299999]
        with patch.object(main.config, 'HEARTBEAT_URL', main.config.SERVER_URL, create=True), \
             patch.object(main.config, 'HEARTBEAT_WIFI_ENABLED', True, create=True), \
             patch.object(main, '_heartbeat_at', None), patch.object(main, '_stationary', False), \
             patch.object(main, 'network_ok', return_value=True), patch.object(main, 'report') as send, \
             patch.object(main.seq, 'current_boot', return_value=42), \
             patch.object(main.battery, 'charge_status', side_effect=[1, 0, -1]), \
             patch.object(main.sim, 'getImsi', return_value='460070000000000', create=True), \
             patch.object(main.net, 'getState', return_value=([0],[5]), create=True) as state, \
             patch.object(main.net, 'getNetMode', return_value=(0,'428','88',7), create=True) as mode, \
             patch.object(main, '_scan_wifi', side_effect=[[], OSError(), ['02:00:00:00:00:01;-60']]) as scan, \
             patch.object(main.net, 'csqQueryPoll', return_value=29, create=True), \
             patch.object(main.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(main.utime, 'ticks_add', lambda a,b:a+b, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True):
            main._arm_heartbeat(0)
            main._heartbeat()
            scan.assert_not_called()
            clock[0] += 1
            main._heartbeat()
            main._heartbeat()
            self.assertEqual(send.call_count, 1)
            self.assertIsNone(send.call_args.args[1])  # default GPS URL
            self.assertEqual(send.call_args.args[0]['rs'], 42)
            self.assertEqual(send.call_args.args[0]['hb'], 1)
            self.assertEqual(send.call_args.args[0]['ch'], 1)
            self.assertEqual(send.call_args.args[0]['wf'], [])
            self.assertIsNone(send.call_args.args[0]['lf'])
            event = send.call_args.args[0]
            self.assertEqual((event['ro'],event['mc'],event['mn']), (1,'428','88'))
            state.return_value = ([0],[1])
            mode.return_value = (0,'460','07',7)
            clock[0] += 300000
            main._heartbeat()
            self.assertEqual(send.call_count, 2)
            self.assertNotIn('wf', send.call_args.args[0])
            self.assertEqual(send.call_args.args[0]['ch'], 0)
            main._stationary = False
            clock[0] += 300000
            main._heartbeat()
            self.assertEqual(scan.call_count, 3)
            self.assertEqual(send.call_count, 3)
            event = send.call_args.args[0]
            self.assertEqual(set(event), {'id','ts','fx','bt','cs','lf','hb','st','wf','rs','ro','mc','mn','ch'})
            self.assertEqual(event['ch'], -1)
            self.assertEqual((event['ro'],event['mc'],event['mn']), (0,'460','07'))
            self.assertFalse(event['st'])
            self.assertEqual(event['wf'], ['02:00:00:00:00:01;-60'])
            self.assertNotIn('wifi_test', event)
            with patch.object(main.battery, 'millivolts', 3649), \
                 patch.object(main.battery, 'charge_status', return_value=1):
                clock[0] += 300000
                main._heartbeat()
                self.assertEqual(scan.call_count, 3)
                self.assertEqual(send.call_count, 4)
                self.assertNotIn('wf', send.call_args.args[0])

    def test_heartbeat_keeps_old_coordinates_out_of_live_position(self):
        with patch.object(main.config, 'HEARTBEAT_URL', 'https://example.com/status', create=True), \
             patch.object(main.config, 'HEARTBEAT_WIFI_ENABLED', False, create=True), \
             patch.object(main.config, 'STATIONARY_WIFI_ENABLED', True, create=True), \
             patch.object(main, '_scan_wifi') as scan, \
             patch.object(main, '_heartbeat_at', 120000), patch.object(main, '_last_fix', (47,106,0)), \
             patch.object(main, 'network_ok', return_value=True), patch.object(main, 'report') as send, \
             patch.object(main.net, 'csqQueryPoll', return_value=29, create=True), \
             patch.object(main.utime, 'ticks_ms', return_value=121000, create=True), \
             patch.object(main.utime, 'ticks_add', lambda a,b:a+b, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True):
            main._heartbeat()
            main._heartbeat()
            send.assert_called_once()
            event = send.call_args.args[0]
            self.assertEqual(event['lf'], {'la': 47, 'lo': 106, 'ag': 121})
            scan.assert_not_called()
            self.assertNotIn('wf', event)
            self.assertNotIn('la',event)
            self.assertEqual(event['fx'],0)

    def test_existing_install_enables_watchdog_after_code_update(self):
        legacy = types.SimpleNamespace(LEDS_ENABLED=False, WATCHDOG_ENABLED=False)
        with patch.object(main, 'config', legacy), patch.object(gnss, 'init'), \
             patch.object(main, '_wdt', None), \
             patch.object(main.utime, 'ticks_diff', lambda a,b:a-b, create=True), \
             patch.object(main.utime, 'ticks_ms', return_value=0, create=True), \
             patch.object(machine, 'WDT', create=True) as watchdog, \
             patch.object(main, 'wait_network', side_effect=StopIteration):
            watchdog.return_value.feed.return_value = 0
            with self.assertRaises(StopIteration):
                main.main()
            watchdog.assert_called_once_with(120)
            watchdog.return_value.feed.assert_called_once()

    def test_watchdog_disabled_or_unavailable(self):
        with patch.object(main, '_wdt', None), patch.object(machine, 'WDT', create=True) as watchdog, \
             patch.object(main.config, 'WATCHDOG_TIMEOUT_S', 0, create=True):
            main._init_watchdog()
            watchdog.assert_not_called()
            watchdog.side_effect = OSError('unsupported')
            main.config.WATCHDOG_TIMEOUT_S = 120
            main._init_watchdog()
            self.assertIsNone(main._wdt)

    def test_watchdog_feeds_during_gps_and_stops_for_update(self):
        with patch.object(main, '_wdt', None), patch.object(machine, 'WDT', create=True) as watchdog, \
             patch.object(main.config, 'WATCHDOG_TIMEOUT_S', 10, create=True), \
             patch.object(main.config, 'LEDS_ENABLED', False), patch.object(main, '_heartbeat'):
            timer = watchdog.return_value
            timer.feed.return_value = timer.stop.return_value = 0
            main._init_watchdog()
            watchdog.assert_called_once_with(120)
            main._gnss_tick()
            self.assertEqual(timer.feed.call_count, 2)
            main._stop_watchdog()
            timer.stop.assert_called_once()
            self.assertIsNone(main._wdt)

    def test_usb_transitions_do_not_request_restart(self):
        with patch.object(main.battery, 'charge_status', side_effect=[0,1,0,1,0]), \
             patch.object(main.battery, 'get_level', return_value=80), \
             patch.object(main.utime, 'ticks_ms', return_value=0, create=True), \
             patch.object(main.led, 'update'), patch.object(main.led, 'set'), \
             patch.object(main.Power, 'powerRestart', create=True) as restart:
            for _ in range(5):
                main.update_leds(True)
            restart.assert_not_called()

    def test_sleep_between_cycles_chunks_to_feed_watchdog(self):
        sleeps = []
        feeds = []
        with patch.object(main.config, 'LEDS_ENABLED', False), \
             patch.object(main.utime, 'sleep_ms', lambda ms: sleeps.append(ms), create=True), \
             patch.object(main, '_feed_wdt', lambda: feeds.append(True)):
            main.sleep_between_cycles(150000)
        self.assertEqual(sleeps, [60000, 60000, 30000])
        self.assertEqual(feeds, [True, True, True, True])

    def test_status_reply_uses_cached_fix_not_gnss(self):
        main._last_fix = (48.1173, 11.5, 1000)
        with patch.object(main.utime, 'ticks_ms', lambda: 721000, create=True), \
             patch.object(main.utime, 'ticks_diff', lambda a,b: a-b, create=True), \
             patch.object(main.battery, 'get_voltage', return_value=3900) as voltage, \
             patch.object(main.seq, 'current_boot', lambda: 3), \
             patch.object(main, 'get_imei', lambda: 'imei123'):
            reply = main.build_status_reply()
        voltage.assert_called_once_with()
        self.assertIn('Bat:66% 3.90V', reply)
        self.assertIn('Loc:48.117300,11.500000', reply)
        self.assertIn('Last fix: 12m ago', reply)
        self.assertIn('Rst:3', reply)
        self.assertIn('IMEI:imei123', reply)

    def test_status_reply_says_searching_without_fix(self):
        main._last_fix = None
        with patch.object(main.battery, 'get_voltage', lambda: 3700), \
             patch.object(main.seq, 'current_boot', lambda: 1), \
             patch.object(main, 'get_imei', lambda: ''):
            reply = main.build_status_reply()
        self.assertIn('Loc:searching', reply)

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
        self.assertEqual(store.read_bulk(2), [{'id':1}])
        self.assertEqual(store.count(), 1)
        with open(store.BUF_FILE + '.bad') as f:
            self.assertEqual(f.read().strip(), 'bad-json')

    def test_torn_append_preserves_next_report_and_ack_order(self):
        store.append({'id':1})
        with open(store.BUF_FILE, 'a') as f:
            f.write('{"id":')
        store.append({'id':2})
        self.assertEqual(store.read_bulk(5), [{'id':1}, {'id':2}])
        store.append({'id':3})
        store.remove(1)
        self.assertEqual(store.read_bulk(5), [{'id':2}, {'id':3}])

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

    def test_report_returns_false_on_error_status(self):
        with patch.object(main.httpka, 'post', return_value=500) as post:
            self.assertFalse(main.report({'id': 'test'}))
        post.assert_called_once()

    def test_gga_quality(self):
        for fix, sats, hdop, expected in [
                (1, 5, '3.5', True), (2, 8, '1', True), (1, 4, '1', False),
                (1, 9, '4', False), (1, 8, '', False), (1, 7, '0', False),
                (6, 9, '1', False), (1, 9, 'nan', False)]:
            p = gnss._parse(nmea('GNGGA,123,4807.038,N,01131.000,E,%d,%d,%s,545.4,M'
                                 % (fix, sats, hdop)))
            self.assertEqual(gnss.usable_fix(p), expected)

    def replay(self, samples):
        motion = main.MotionFilter()
        accepted = []
        with patch.object(main.utime, 'ticks_diff', lambda a,b: a-b, create=True):
            for t, meters, speed in samples:
                pos = None if meters is None else dict(lat=47+meters/111195, lon=106, speed=speed)
                if motion.observe(pos, t*1000):
                    accepted.append(t)
        return motion, accepted

    def test_idle_drift_speed_spikes_and_periodic_report(self):
        m, reports = self.replay([(0,0,0),(30,6,2),(60,-8,12),(90,9,0),
                                  (150,140,1),(160,3,0),(280,-7,0),(600,4,0)])
        self.assertEqual(reports, [0,600])
        self.assertEqual(m.anchor, (47,106))
        self.assertEqual(main.report_interval({}, m.quiet), 120)

    def test_walking_driving_and_jump(self):
        m, reports = self.replay([(0,0,0),(30,2,0),(60,1,0),(90,0,0),
                                  (150,24,2),(160,36,2),(190,70,2),(220,900,1),
                                  (230,100,2),(240,112,2),(270,490,25),(285,690,25)])
        self.assertEqual(reports, [0,160,190,240,270,285])
        self.assertTrue(m.moving)

    def test_gap_and_relocation_without_speed(self):
        m, reports = self.replay([(0,0,None),(30,40,None),(40,None,None),
                                  (240,400,None),(250,402,None)])
        self.assertEqual(reports, [0,250])

    def test_delayed_confirmation_and_opposite_drift(self):
        _, reports = self.replay([(0,0,0),(62,35,1),(124,-38,1),(186,1,0),
                                  (248,45,2),(310,101,2)])
        self.assertEqual(reports, [0,310])

    def test_new_stop_after_signal_gap(self):
        m, reports = self.replay([(0,0,2),(120,None,None),(158,48,1),
                                  (220,61,0),(282,77,0),(344,78,0)])
        self.assertEqual(reports, [0,282])
        self.assertFalse(m.moving)

    def test_ambiguous_stationary_fixes_end_fast_sampling(self):
        m, reports = self.replay([(0,0,0),(30,1,0),(60,2,0),(90,3,0),
                                  (150,38,0),(160,39,0),(170,37,0)])
        self.assertEqual(reports,[0])
        self.assertIsNone(m.pending)
        self.assertGreaterEqual(m.quiet,3)

    def test_slow_walk_without_speed(self):
        _, reports = self.replay([(0,0,None),(30,15,None),(60,34,None),(70,42,None)])
        self.assertEqual(reports,[0,70])

    def test_drive_without_speed_and_impossible_jump(self):
        _, reports = self.replay([(0,0,None),(30,450,None),(40,600,None),
                                  (70,5000,None),(80,7000,None)])
        self.assertEqual(reports,[0,40])

    def test_report_live_piggybacks_queue(self):
        with patch.object(main.store, 'read_bulk', return_value=[{'sq': 9}, {'sq': 10}]), \
             patch.object(main.store, 'remove') as remove, \
             patch.object(main, 'report', return_value=True) as report:
            self.assertTrue(main.report_live({'sq': 11}))
        report.assert_called_once_with([{'sq': 11}, {'sq': 9}, {'sq': 10}], None)
        remove.assert_called_once_with(2)

    def test_report_live_sends_alone_when_queue_empty(self):
        with patch.object(main.store, 'read_bulk', return_value=[]), \
             patch.object(main, 'report', return_value=True) as report:
            self.assertTrue(main.report_live({'sq': 11}))
        report.assert_called_once_with({'sq': 11}, None)

    def test_report_live_falls_back_to_single_when_batch_rejected(self):
        with patch.object(main.store, 'read_bulk', return_value=[{'sq': 9}]), \
             patch.object(main.store, 'remove') as remove, \
             patch.object(main, 'report', side_effect=[False, True]) as report:
            main._upload_errors = 0
            self.assertTrue(main.report_live({'sq': 11}))
        self.assertEqual(report.call_args_list[0].args[0], [{'sq': 11}, {'sq': 9}])
        self.assertEqual(report.call_args_list[1].args[0], {'sq': 11})
        remove.assert_not_called()

    def test_report_live_no_fallback_on_network_error(self):
        with patch.object(main.store, 'read_bulk', return_value=[{'sq': 9}]), \
             patch.object(main, 'report', return_value=False) as report:
            main._upload_errors = 1
            self.assertFalse(main.report_live({'sq': 11}))
        report.assert_called_once()

    def test_flush_batches_and_removes_whole_queue(self):
        for i in range(5):
            store.append({'id': i})
        with patch.object(main, 'network_ok', return_value=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main, 'report', return_value=True) as report:
            main.flush_buffer()
        self.assertEqual(report.call_args.args[0], [{'id': i} for i in range(5)])
        self.assertEqual(store.count(), 0)

    def test_flush_keeps_queue_when_server_rejects_batch(self):
        for i in range(3):
            store.append({'id': i})
        with patch.object(main, 'network_ok', return_value=True), \
             patch.object(main, '_feed_wdt', lambda: None), \
             patch.object(main, 'report', return_value=False):
            main.flush_buffer()
        self.assertEqual(store.count(), 3)

    def test_silent_uart_cannot_replay_old_fix(self):
        old = (nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M') + '\n').encode()
        data = bytearray(old)
        def read(n):
            result = bytes(data[:n])
            del data[:n]
            return result
        uart = types.SimpleNamespace(any=lambda: len(data), read=read)
        with patch.object(gnss, '_uart', uart), patch.object(gnss, '_buf', old), \
             patch.object(gnss.utime, 'ticks_ms', side_effect=range(0, 500, 10), create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a,b: a+b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a,b: a-b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', create=True):
            self.assertIsNone(gnss.get_position(100))
            self.assertFalse(data)

    def test_gnss_returns_fix_even_when_assistance_write_fails(self):
        clock = [0]
        sentence = nmea('GNGGA,123,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        with patch.object(gnss, '_uart', types.SimpleNamespace(any=lambda: 0)), \
             patch.object(gnss, '_read_line', side_effect=[sentence] + [None] * 200), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            def failed_write(uart):
                raise OSError('UART busy')
            result = gnss.get_position(120000, assist=failed_write)
        self.assertIsNotNone(result)
        self.assertLess(clock[0], 2000)

    def test_gnss_waits_through_empty_gga_for_late_fix(self):
        clock = [0]
        empty = nmea('GNGGA,120000,,,,,0,00,99.9,,,,,,')
        view = nmea('GPGSV,2,1,08,01,40,083,41')
        self.assertEqual(gnss._parse(view)['view'], 8)
        valid = nmea('GNGGA,120225,4807.038,N,01131.000,E,1,08,1.0,545.4,M')
        def line():
            if clock[0] == 145000:
                return valid
            if clock[0] % 1000 == 0:
                return empty
            if clock[0] % 1000 == 500:
                return view
        with patch.object(gnss, '_uart', types.SimpleNamespace(any=lambda: 0)), \
             patch.object(gnss, '_read_line', line), \
             patch.object(gnss.utime, 'ticks_ms', lambda: clock[0], create=True), \
             patch.object(gnss.utime, 'ticks_add', lambda a, b: a + b, create=True), \
             patch.object(gnss.utime, 'ticks_diff', lambda a, b: a - b, create=True), \
             patch.object(gnss.utime, 'sleep_ms', lambda n: clock.__setitem__(0, clock[0] + n), create=True):
            self.assertIsNone(gnss.get_position(120000))
            self.assertEqual(clock[0], 120000)
            clock[0] = 0
            result = gnss.get_position(180000)
        self.assertEqual(result['sats'], 8)
        self.assertEqual(clock[0], 146500)

    def test_status_works_with_full_queue_and_no_http(self):
        with patch.object(store, 'MAX_ENTRIES', 0), \
             patch.object(main.config, 'SMS_COMMANDS_ENABLED', True), \
             patch.object(main.config, 'SMS_ALLOWED_SENDERS', ('12345678',)), \
             patch.object(main.sms, 'searchTextMsg', return_value=('12345678','STATUS',6), create=True), \
             patch.object(main.sms, 'sendTextMsg', create=True) as send, \
             patch.object(main.sms, 'deleteMsg', create=True) as delete, \
             patch.object(main, 'report') as post:
            main.sms_callback((0, 1))
            send.assert_called_once()
            delete.assert_called_once_with(1)
            post.assert_not_called()

    def test_internal_type_error_never_replays_post(self):
        with patch.object(main.httpka, 'post', side_effect=TypeError('internal')) as post:
            self.assertFalse(main.report({}))
            post.assert_called_once()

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

    def test_main_local_imports_after_sys_path(self):
        # On the tracker the boot loader does not have /usr on sys.path, so
        # project modules (httpka, gnss, ...) must be imported after the append.
        root = pathlib.Path(__file__).resolve().parent
        lines = (root / 'main.py').read_text(encoding='utf-8').splitlines()
        setup = next(number for number, line in enumerate(lines, 1)
                     if line.strip().startswith("sys.path.append('/usr')"))
        local = {p.stem for p in root.glob('*.py')}
        for number, line in enumerate(lines, 1):
            if line.startswith(('import ', 'from ')):
                name = line.split()[1].split('.')[0].rstrip(',')
                if name in local:
                    self.assertGreater(number, setup,
                                       'main.py imports %s before /usr is on sys.path' % name)


if __name__ == '__main__':
    unittest.main()
