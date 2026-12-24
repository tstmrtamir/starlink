"""PC installer checks with a simulated USB port."""
import unittest
from unittest.mock import Mock, patch

import install_new as installer


class InstallerTests(unittest.TestCase):
    def provision(self, status):
        port = Mock()
        imei = '123456789012345'
        answers = [imei, installer.FIRMWARE, '0', 'system_config.json',
                   '4096 67', imei, '44', status]
        with patch.object(installer, 'command'), patch.object(installer, 'query', side_effect=answers), \
                patch.object(installer, 'matches', return_value=True):
            no_sim = installer.install(port, {'main.py': b'pass'}, '')
        port.write.assert_called_once_with(b'\x04')
        return port, no_sim

    def test_no_sim_stops_at_boot(self):
        port, no_sim = self.provision('0')
        port.readline.side_effect = [b'soft reboot\r\n', b'=== ZX910 tracker starting ===\r\n',
                                     b'[wdt] enabled 120\r\n']
        installer.monitor(port, no_sim)
        self.assertEqual(port.readline.call_count, 3)

    def test_ready_locked_and_unknown_still_monitor(self):
        for state in ('1', '2', '-1'):
            port, no_sim = self.provision(state)
            port.readline.side_effect = [b'=== ZX910 tracker starting ===', b'[heartbeat] sent=True']
            installer.monitor(port, no_sim)
            self.assertEqual(port.readline.call_count, 2)

    def test_no_sim_requires_startup_confirmation(self):
        with patch.object(installer.time, 'monotonic', side_effect=[0, 16]):
            with self.assertRaisesRegex(RuntimeError, 'startup was not confirmed'):
                installer.monitor(Mock(), True)


if __name__ == '__main__':
    unittest.main()
