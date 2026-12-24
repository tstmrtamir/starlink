"""No hardware imports. Only the test fixture supplies a charger profile."""
import unittest
from unittest.mock import Mock, patch

import charger


class ReaderTests(unittest.TestCase):
    raw = bytes.fromhex('C0 48 C2 37 00 04 79 00 00 00 00 2D 31 35 39')

    def setUp(self):
        self.bus = Mock(spec=['read'])
        self.reader = charger.ChargerReader(self.bus)
        self.indices = []

        def read(addr, index, size, data, length, delay):
            self.assertEqual((addr, size, length, delay), (0x6a, 1, 1, 0))
            self.indices.append(index[0])
            data[0] = self.raw[index[0]]
            return 0
        self.bus.read.side_effect = read

    def test_single_byte_snapshot(self):
        self.assertEqual(self.reader.snapshot(), self.raw)
        self.assertEqual(self.indices, list(range(15)) + [3])

    def test_failed_read_discards_partial_snapshot(self):
        self.bus.read.side_effect = [0, 0, -1]
        with self.assertRaises(OSError):
            self.reader.snapshot()

    def test_unstable_id(self):
        self.reader.identity = lambda: 0x38
        with self.assertRaises(ValueError):
            self.reader.snapshot()

    def test_out_of_range(self):
        for index in (-1, 15):
            with self.assertRaises(ValueError):
                self.reader.read(index)
        self.bus.read.assert_not_called()


class ChargerTests(unittest.TestCase):
    def setUp(self):
        self.d = Mock()
        for name in ('disable', 'safe', 'configure', 'verify', 'enable', 'feed'):
            getattr(self.d, name).return_value = True
        self.d.ms_since_feed.return_value = 10000
        self.d.limits.return_value = (4190, 4210, 450, 20)
        self.d.cell.return_value = (3800, 0, 210)
        self.usb = Mock(return_value=1)
        self.identity = Mock(return_value=55)
        self.c = charger.ChargeCycle()

    def start(self):
        with patch.object(charger, 'approved_profile', return_value=self.d):
            return self.c.start(self.identity, self.usb)

    def test_no_real_profile(self):
        for code in range(256):
            self.assertIsNone(charger.approved_profile(code))
        self.assertEqual(self.c.start(self.identity, self.usb),
                         'unsupported controller or pack')
        self.assertEqual(self.identity.call_count, 2)
        self.assertEqual(self.c.services, 0)

    def test_803040_limits(self):
        self.assertTrue(charger.pack_limits(4180, 4230, 500, 20))
        for bad in [(4179, 4230, 500, 20), (4190, 4231, 500, 20),
                    (4190, 4210, 501, 20), (4190, 4210, 450, 50),
                    (4190, 4210, None, 20)]:
            self.d.limits.return_value = bad
            self.c = charger.ChargeCycle()
            self.assertEqual(self.start(), 'unsafe')
        self.d.configure.assert_not_called()

    def test_no_temperature_no_start(self):
        self.d.cell.return_value = (3700, 0, None)
        self.assertEqual(self.start(), 'unsafe')
        self.d.enable.assert_not_called()

    def test_803040_runtime_stop(self):
        for bad in [(3400, 0, 200), (4231, 0, 200), (3800, 501, 200),
                    (3800, 0, -1), (3800, 0, 451), (3800, 0, None)]:
            self.c = charger.ChargeCycle()
            self.d.cell.return_value = (3800, 0, 200)
            self.assertEqual(self.start(), 'active')
            self.d.cell.return_value = bad
            self.assertEqual(self.c.service(), 'unsafe')
            self.assertIsNone(self.c.driver)

    def test_unstable_or_unavailable(self):
        self.identity.side_effect = [55, 54]
        self.assertEqual(self.start(), 'ID error')
        self.d.disable.assert_not_called()
        self.usb.return_value = -1
        self.c = charger.ChargeCycle()
        self.assertEqual(self.start(), 'no USB')

    def test_configuration_faults(self):
        for name in ('configure', 'verify'):
            for stage in ('reset', 'limits', 'control', 'current', 'timer'):
                with self.subTest(name=name, stage=stage):
                    self.c = charger.ChargeCycle()
                    self.d.reset_mock(side_effect=True)
                    getattr(self.d, name).side_effect = lambda step: step != stage
                    self.assertEqual(self.start(), stage)
                    self.d.enable.assert_not_called()
                    self.assertEqual(self.d.disable.call_count, 2)

    def test_final_readback(self):
        self.d.verify.side_effect = lambda step: step != 'all'
        self.assertEqual(self.start(), 'enable blocked')
        self.d.enable.assert_not_called()

    def test_failure_to_disable(self):
        self.d.disable.side_effect = OSError()
        self.assertEqual(self.start(), 'disable unconfirmed')
        self.d.configure.assert_not_called()
        self.d.enable.assert_not_called()

    def test_initial_safety_check(self):
        self.d.safe.return_value = False
        self.assertEqual(self.start(), 'unsafe')
        self.d.enable.assert_not_called()

    def test_enable_fault(self):
        self.d.enable.side_effect = OSError()
        self.assertEqual(self.start(), 'communication error')
        self.assertEqual(self.d.disable.call_count, 2)
        self.d.feed.assert_not_called()

    def test_running_faults(self):
        for fault in ('usb', 'identity', 'bus', 'feed', 'temperature', 'late'):
            with self.subTest(fault=fault):
                self.c = charger.ChargeCycle()
                self.usb.return_value = 1
                self.identity.return_value = 55
                self.d.reset_mock(side_effect=True)
                self.d.feed.return_value = self.d.safe.return_value = True
                self.assertEqual(self.start(), 'active')
                if fault == 'usb':
                    self.usb.return_value = 0
                elif fault == 'identity':
                    self.identity.return_value = 54
                elif fault == 'bus':
                    self.d.verify.side_effect = OSError()
                elif fault == 'feed':
                    self.d.feed.return_value = False
                elif fault == 'temperature':
                    self.d.safe.return_value = False
                else:
                    self.d.ms_since_feed.return_value = 11001
                self.assertNotEqual(self.c.service(), 'active')
                self.assertEqual(self.d.disable.call_count, 2)
                self.assertEqual(self.c.services, 1)

    def test_one_cycle(self):
        self.assertEqual(self.start(), 'active')
        self.assertEqual([c.args[0] for c in self.d.configure.call_args_list],
                         ['reset', 'limits', 'control', 'current', 'timer'])
        self.d.ms_since_feed.return_value = 9999
        self.assertEqual(self.c.service(), 'active')
        self.assertEqual(self.d.feed.call_count, 1)
        self.d.ms_since_feed.return_value = 10000
        for _ in range(29):
            self.assertEqual(self.c.service(), 'active')
        self.assertEqual(self.c.service(), 'cycle complete')
        self.assertEqual(self.d.feed.call_count, 30)
        self.assertEqual(self.d.disable.call_count, 2)
        self.assertEqual(self.start(), 'restart blocked')
        self.d.enable.assert_called_once()

class WorkerTests(unittest.TestCase):
    def setUp(self):
        from virtual_charger import VirtualWorker, VirtualCharger
        self.now = 0
        self.w = VirtualWorker(lambda: 170, lambda: 1)
        self.d = self.w.virtual = VirtualCharger(lambda: self.now, lambda a, b: a-b)

    def sleep(self, ms):
        self.now += ms

    def test_factory_timing(self):
        self.w.run(self.sleep)
        self.assertEqual(self.d.levels, [1,0,1]*241)
        self.assertEqual(len(self.d.feeds), 7230)
        self.assertEqual(self.d.feeds[:31], list(range(0,300000,10000))+[302000])
        self.assertTrue(self.w.done)

    def test_detach(self):
        self.w.usb = lambda: int(self.now < 1250)
        self.w.run(self.sleep)
        self.assertEqual(self.d.levels, [1,0,1])
        self.assertEqual(self.d.feeds, [0])
        self.assertEqual(self.now, 1250)

    def test_late(self):
        self.w.run(lambda ms: self.sleep(11001))
        self.assertEqual(self.w.cycle.state, 'late service')
        self.assertEqual(self.d.levels, [1,0,1])

    def test_exception(self):
        self.w.run(Mock(side_effect=OSError()))
        self.assertEqual(self.w.cycle.state, 'worker error')
        self.assertEqual(self.d.levels, [1,0,1])

    def test_hardware_block(self):
        w = charger.ChargeWorker(lambda: 55, lambda: 1)
        w.run(self.sleep)
        self.assertEqual(w.cycle.state, 'unsupported controller or pack')
        self.assertEqual(w.cycle.services, 0)
