"""Host-side tests for the DA215S motion driver. No hardware required."""
import sys
import types
import unittest
from unittest.mock import Mock, patch

import motion


class MotionTests(unittest.TestCase):
    def test_moving_detects_delta(self):
        m = motion.Motion(threshold=2000)
        m.read = Mock(side_effect=[(0, 0, -17500), (0, 0, -17500), (5000, 0, -17500)])
        self.assertFalse(m.moving())   # first read: establishes baseline
        self.assertFalse(m.moving())   # still: delta 0
        self.assertTrue(m.moving())    # moving: delta 5000
        self.assertEqual(m.quiet, 0)   # reset on movement

    def test_quiet_increments_when_still(self):
        m = motion.Motion(threshold=2000)
        m.read = Mock(side_effect=[(0, 0, -17500)] * 5)
        for _ in range(5):
            m.moving()
        self.assertEqual(m.quiet, 4)   # 1 baseline + 4 still increments

    def test_close_keeps_gpio40_high(self):
        # GPIO40 is the shared bus/USB power rail: releasing it drops USB.
        modes = {}

        class Pin:
            GPIO40, GPIO23 = 40, 23
            OUT, IN, PULL_DISABLE = 1, 0, 0

            def __init__(self, gpio, mode, pull, level=0):
                modes[gpio] = mode

            def write(self, value):
                pass

        class I2C:
            I2C0, STANDARD_MODE = 0, 1

            def __init__(self, *args):
                pass

            def read(self, addr, reg, rlen, buf, size, delay):
                buf[0] = 0x1E
                return 0

            def write(self, *args):
                return 0

            def close(self):
                pass

        machine = types.SimpleNamespace(Pin=Pin, I2C=I2C)
        utime = types.SimpleNamespace(sleep_ms=lambda ms: None)
        m = motion.Motion(threshold=2000)
        with patch.dict(sys.modules, machine=machine, utime=utime):
            m._open()
            m._close()
        self.assertEqual(modes.get(40), Pin.OUT)
        self.assertEqual(modes.get(23), Pin.IN)


if __name__ == '__main__':
    unittest.main()
