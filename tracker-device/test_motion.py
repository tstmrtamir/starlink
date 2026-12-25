"""Host-side tests for the DA215S motion driver. No hardware required."""
import unittest
from unittest.mock import Mock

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


if __name__ == '__main__':
    unittest.main()
