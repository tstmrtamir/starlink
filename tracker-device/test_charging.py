"""Host-side tests for the production charging driver. No hardware required."""
import sys
import types
import unittest
from unittest.mock import Mock, patch

import charging


class ChargingTests(unittest.TestCase):
    def setUp(self):
        self.battery = types.SimpleNamespace(charge_status=Mock(return_value=1), get_voltage=Mock(return_value=3800))
        self.aw2023 = types.SimpleNamespace(show=Mock(), init=Mock())
        modules = patch.dict(sys.modules, battery=self.battery, config=types.SimpleNamespace(CHARGING_ENABLED=True),
                             aw2023=self.aw2023)
        modules.start()
        self.addCleanup(modules.stop)
        self.profile = Mock()
        self.profile.safe.return_value = self.profile.verify.return_value = True
        self.profile.limits.return_value = (4180, 4230, 500, 20)
        self.profile.cell.return_value = (3800, 300, 220)
        profile = patch.object(charging, 'approved_profile', return_value=self.profile)
        profile.start()
        self.addCleanup(profile.stop)
        self.c = charging.Charger()
        self.c._rd = Mock(return_value=0x37)
        self.c._open = Mock()
        self.c._close = Mock()
        self.c._sequence = Mock()
        self.c.is_charging = Mock(return_value=True)
        self.c.is_full = Mock(return_value=False)

    def test_off_to_charging_on_usb(self):
        with patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()
        self.assertEqual(self.c.state, 'charging')
        self.c._sequence.assert_called_once()

    def test_stays_off_without_usb(self):
        with patch.object(self.battery, 'charge_status', return_value=0):
            self.c.tick()
        self.assertEqual(self.c.state, 'off')
        self.c._sequence.assert_not_called()

    def test_full_after_three_confirmations(self):
        self.c.state = 'charging'
        self.c.is_full = Mock(return_value=True)
        with patch.object(self.battery, 'charge_status', return_value=1):
            for _ in range(2):
                self.c.tick()
            self.assertEqual(self.c.state, 'charging')
            self.c.tick()
        self.assertEqual(self.c.state, 'full')
        self.c._close.assert_not_called()   # bus + LED stay on to show green

    def test_led_red_while_charging_green_when_full(self):
        self.c._bus = Mock()
        with patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()   # off -> charging
        self.assertEqual(self.c.state, 'charging')
        self.c.aw2023.show.assert_called_with(self.c._bus, 'red')
        self.c.is_full = Mock(return_value=True)
        self.c._full = 2
        with patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()   # charging -> full
        self.assertEqual(self.c.state, 'full')
        self.c.aw2023.show.assert_called_with(self.c._bus, 'green')

    def test_led_off_on_usb_removal(self):
        self.c._bus = Mock()
        self.c.state = 'charging'
        with patch.object(self.battery, 'charge_status', return_value=0):
            self.c.tick()
        self.assertEqual(self.c.state, 'off')
        self.c.aw2023.show.assert_called_with(self.c._bus, 'off')

    def test_unexpected_status_rearms(self):
        self.c.state = 'charging'
        self.c.is_charging = Mock(return_value=False)
        with patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()
        self.c._sequence.assert_called_once()   # re-arm on the ~35-min timer
        self.assertEqual(self.c.state, 'charging')

    def test_failed_status_read_latches_fault(self):
        self.c.state = 'charging'
        self.c.is_charging.side_effect = OSError()
        with patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()
            self.c.tick()
        self.assertEqual(self.c.state, 'fault')
        self.c._sequence.assert_not_called()

    def test_no_restart_on_missing_voltage(self):
        self.c.state = 'full'
        with patch.object(self.battery, 'charge_status', return_value=1), \
             patch.object(self.battery, 'get_voltage', return_value=0):
            self.c.tick()
        self.assertEqual(self.c.state, 'fault')
        self.c._sequence.assert_not_called()

    def test_usb_removal_disables(self):
        self.c.state = 'charging'
        with patch.object(self.battery, 'charge_status', return_value=0):
            self.c.tick()
        self.assertEqual(self.c.state, 'off')
        self.c._close.assert_called_once()

    def test_full_stays_until_usb_removal(self):
        self.c.state = 'full'
        with patch.object(self.battery, 'charge_status', return_value=1), \
             patch.object(self.battery, 'get_voltage', return_value=4100):
            self.c.tick()
        self.assertEqual(self.c.state, 'full')
        self.c._sequence.assert_not_called()

    def test_is_full_uses_voltage_threshold(self):
        c = charging.Charger()  # fresh instance: real is_full(), not the setUp mock
        with patch.object(self.battery, 'get_voltage', return_value=4180):
            self.assertTrue(c.is_full())
        with patch.object(self.battery, 'get_voltage', return_value=4179):
            self.assertFalse(c.is_full())

    def test_full_recharges_when_voltage_sags(self):
        self.c.state = 'full'
        with patch.object(self.battery, 'get_voltage', return_value=4049), \
             patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()
        self.assertEqual(self.c.state, 'charging')
        self.c._sequence.assert_called_once()

    def test_full_stays_when_voltage_holds(self):
        self.c.state = 'full'
        with patch.object(self.battery, 'get_voltage', return_value=4100), \
             patch.object(self.battery, 'charge_status', return_value=1):
            self.c.tick()
        self.assertEqual(self.c.state, 'full')
        self.c._sequence.assert_not_called()

    def test_missing_profile_charges_anyway(self):
        charging.approved_profile.return_value = None
        self.c.tick()
        self.assertEqual(self.c.state, 'charging')
        self.c._open.assert_called_once()

    def test_config_off_blocks_direct_enable(self):
        self.c.config.CHARGING_ENABLED = False
        self.assertFalse(self.c.enable())
        self.c._open.assert_not_called()

    def test_unqualified_limits_charges_anyway(self):
        self.profile.limits.return_value = (4180, 4230, 501, 20)
        self.c.tick()
        self.assertEqual(self.c.state, 'charging')
        self.c._open.assert_called_once()

    def test_sequence_enables_pin(self):
        c = charging.Charger()
        c._pin30 = Mock()
        c._rd = Mock(return_value=0x37)
        c._wr = Mock()
        c._sequence()   # no verify gate; still drives GPIO30 low
        self.assertIn(unittest.mock.call(0), c._pin30.write.call_args_list)

    def test_full_ignores_cell_profile(self):
        self.c.is_full.return_value = True
        for cell in [(4200,501,200),(4200,1,None),(4200,1,451),(4231,1,220)]:
            self.profile.cell.return_value = cell
            self.c.state = 'charging'
            self.c._full = 0
            self.c.tick()
            self.assertEqual(self.c.state, 'charging')   # cell profile not consulted

    def test_sequence_writes_factory_registers(self):
        c = charging.Charger()
        writes = []
        c._rd = Mock(return_value=0x37)
        c._wr = Mock(side_effect=lambda reg, val: writes.append((reg, val)))
        c._pin30 = Mock()
        c._sequence()
        # 15 setup writes + 1 post-low control write.
        self.assertEqual(len(writes), 16)
        self.assertEqual(writes[0], (4, 0x80))
        self.assertEqual(writes[1], (6, 0x7C))
        self.assertIn((2, 0xC2), writes)
        self.assertEqual(writes[-1], (1, 0x48))
        c._pin30.write.assert_any_call(0)   # GPIO30 low (enable)

    def test_close_keeps_gpio40_high(self):
        # GPIO40 powers the shared bus and USB; disabling must never release it.
        modes = {}

        class Pin:
            GPIO30, GPIO37, GPIO40 = 30, 37, 40
            OUT, IN, PULL_DISABLE = 1, 0, 0

            def __init__(self, gpio, mode, pull, level=0):
                modes[gpio] = mode

            def write(self, value):
                pass

        class I2C:
            I2C0, STANDARD_MODE = 0, 1

            def __init__(self, *args):
                pass

            def read(self, *args):
                return 0

            def write(self, *args):
                return 0

            def close(self):
                pass

        machine = types.SimpleNamespace(Pin=Pin, I2C=I2C)
        c = charging.Charger()
        with patch.dict(sys.modules, machine=machine):
            c._open()
            c._close()
        self.assertIsNotNone(c._pin40)
        self.assertEqual(modes.get(40), Pin.OUT)

    def test_voltage_accepts_charging_terminal_levels(self):
        c = charging.Charger()
        # 4271 mV was the real charging terminal reading on 0635 (resting 4130 mV).
        for mv in (4240, 4271):
            with patch.object(self.battery, 'get_voltage', return_value=mv):
                self.assertEqual(c._voltage(), mv)
                self.assertTrue(c.is_full())   # above CHARGING_FULL_MV (4180)
        for bad in (0, 3400, 4301):
            with patch.object(self.battery, 'get_voltage', return_value=bad):
                with self.assertRaises(ValueError):
                    c._voltage()


if __name__ == '__main__':
    unittest.main()
