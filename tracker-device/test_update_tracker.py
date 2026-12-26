"""Exercise the PC updater against a temporary simulated tracker filesystem."""
import base64
import os
import pathlib
import tempfile
import types
import unittest
from unittest.mock import patch

import install_new
import update_tracker as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.device = pathlib.Path(temp.name) / 'usr'
        self.device.mkdir()
        self.backup = self.device.parent / 'backup'
        self.free = 44
        self.original = {'main.py': b"print('ZX910 tracker starting')\n", 'led.py': b'x=1\n',
                         'config.py': b'private', 'seq.txt': b'47', 'buffer.txt': b'queued'}
        for name, data in self.original.items():
            (self.device / name).write_bytes(data)
        self.files = {'led.py': b'x=2\n', 'main.py': self.original['main.py'] + b'y=3\n'}
        def local(path):
            assert path.startswith('/usr')
            return self.device / pathlib.PurePosixPath(path).relative_to('/usr')
        fs = types.SimpleNamespace(
            listdir=lambda path: os.listdir(local(path)),
            stat=lambda path: local(path).stat(),
            statvfs=lambda path: (4096, 0, 0, self.free),
            remove=lambda path: local(path).unlink(),
            rename=lambda a,b: local(a).rename(local(b)))
        self.env = dict(uos=fs, open=lambda p,m: local(p).open(m),
                        modem=types.SimpleNamespace(getDevImei=lambda: '123456789012345',
                                                    getDevFwVersion=lambda: updater.FIRMWARE),
                        sim=types.SimpleNamespace(getStatus=lambda: '0'),
                        ubinascii=types.SimpleNamespace(a2b_base64=base64.b64decode,
                                                        b2a_base64=base64.b64encode))
        def command(port, code):
            result = []
            self.env['print'] = lambda tag, value: result.append('%s %s\n' % (tag, value))
            if not code.startswith('import modem'):
                exec(code, self.env)
            return ''.join(result).encode()
        for module, name, value in [(updater, 'BACKUPS', self.backup),
                                    (updater, 'command', command),
                                    (install_new, 'command', command)]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)

    def current(self):
        return {p.name: p.read_bytes() for p in self.device.iterdir()}

    def test_changed_only_and_repeat(self):
        self.files['led.py'] = self.original['led.py']
        self.assertTrue(updater.update(None, self.files))
        self.assertEqual(self.current(), {**self.original, **self.files})
        updater.update(None, self.files)
        backups = list(self.backup.rglob('*.py'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.original['main.py'])

    def test_add_charging_to_legacy_tracker(self):
        self.files['charging.py'] = b'new = True\n'
        updater.update(None, self.files)
        self.assertEqual(self.current(), {**self.original, **self.files})

    def test_added_module_rollback(self):
        self.files['charging.py'] = b'new = True\n'
        with patch.object(updater, 'matches', side_effect=[True]*5+[False]):
            with self.assertRaisesRegex(RuntimeError, 'Installed readback'):
                updater.update(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_add_any_new_module(self):
        # A new module that has no special-casing anywhere (not charging.py)
        # must deploy and be removed on rollback via the generic marker.
        self.files['motion.py'] = b'THRESHOLD = 3\n'
        updater.update(None, self.files)
        self.assertEqual(self.current(), {**self.original, **self.files})

    def test_new_module_rollback(self):
        self.files['motion.py'] = b'THRESHOLD = 3\n'
        with patch.object(updater, 'matches', side_effect=[True]*5+[False]):
            with self.assertRaisesRegex(RuntimeError, 'Installed readback'):
                updater.update(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_recover_leftover_new_module_before_update(self):
        # A previous interrupted update left motion.py plus the marker and PENDING.
        (self.device / 'motion.py').write_bytes(b'THRESHOLD = 1\n')
        (self.device / updater.ADDED).write_bytes(b'motion.py')
        (self.device / updater.PENDING).write_bytes(b'1')
        self.files['motion.py'] = b'THRESHOLD = 4\n'
        updater.update(None, self.files)
        # recover() removed the leftover, then the update re-added it with the marker.
        self.assertEqual(self.current(), {**self.original, **self.files})

    def test_package_include_config(self):
        # config.py is excluded by default (settings preserved) and included only
        # when the --config flag is passed through to package().
        self.assertNotIn('config.py', updater.package())
        self.assertIn('config.py', updater.package(include_config=True))

    def test_deploy_config(self):
        self.files['config.py'] = b'SERVER_URL = "https://example.com"\n'
        updater.update(None, self.files)
        self.assertEqual(self.current()['config.py'], b'SERVER_URL = "https://example.com"\n')

    def test_wifi_toggle_only_changes_device_setting(self):
        main = self.original['main.py'] + b'# HEARTBEAT_WIFI_ENABLED\n'
        (self.device / 'main.py').write_bytes(main)
        cfg = b"DEVICE_ID = ''\r\nHEARTBEAT_WIFI_ENABLED = True  # scan\r\n"
        (self.device / 'config.py').write_bytes(cfg)
        updater.update(None, self.files, wifi=False)
        self.assertEqual(self.current(), {**self.original, 'main.py': main,
                                         'config.py': cfg.replace(b'True', b'False')})
        updater.update(None, self.files, wifi=False)
        self.assertEqual(len(list(self.backup.rglob('config.py'))), 1)
        updater.update(None, self.files, wifi=True)
        self.assertEqual((self.device / 'config.py').read_bytes(), cfg)

    def test_wifi_overrides_legacy_setting_without_removing_it(self):
        old = b'STATIONARY_WIFI_ENABLED = True'
        self.assertEqual(updater.wifi_config(old, False), old + b'\nHEARTBEAT_WIFI_ENABLED = False\n')

    def test_recover_config_during_ordinary_update(self):
        (self.device / updater.PENDING).write_bytes(b'1')
        (self.device / 'config.py').rename(self.device / ('config.py' + updater.OLD))
        updater.update(None, self.files)
        self.assertEqual(self.current()['config.py'], self.original['config.py'])

    def test_failed_final_readback_rolls_back_all(self):
        with patch.object(updater, 'matches', side_effect=[True, True, True, False]):
            with self.assertRaisesRegex(RuntimeError, 'Installed readback'):
                updater.update(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_failed_staging_preserves_all(self):
        with patch.object(updater, 'matches', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'Staged readback'):
                updater.update(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_recover_interrupted_rename(self):
        (self.device / updater.PENDING).write_bytes(b'1')
        for name, data in self.files.items():
            (self.device / name).rename(self.device / (name + updater.OLD))
            (self.device / (name if name == 'led.py' else name + updater.NEW)).write_bytes(data)
        updater.recover(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_reject_wrong_tracker_or_low_space(self):
        with self.assertRaisesRegex(RuntimeError, 'identity'):
            updater.update(None, self.files, '0000')
        self.free = 2
        with self.assertRaisesRegex(RuntimeError, 'space'):
            updater.update(None, self.files)
        self.assertEqual(self.current(), self.original)

    def test_reject_blank_or_unrecognized_tracker(self):
        (self.device / 'main.py').unlink()
        with self.assertRaisesRegex(RuntimeError, 'installed tracker'):
            updater.update(None, self.files)
        (self.device / 'main.py').write_bytes(b'print(123)')
        with self.assertRaisesRegex(RuntimeError, 'Unrecognized'):
            updater.update(None, self.files)
        self.assertFalse(self.backup.exists())

    def test_compact_when_storage_limited(self):
        self.free = 2
        self.files['led.py'] = self.original['led.py']
        self.files['main.py'] += b'#' + b'x' * 5000 + b'\ny=4\n'
        updater.update(None, self.files)
        self.assertEqual(self.current()['main.py'], self.original['main.py'] + b'y=3\ny=4\n')

    def test_config_only_update_fits_in_two_blocks(self):
        self.free = 2
        self.files = {'config.py': b'DEVICE_ID=""\n', 'main.py': self.original['main.py']}
        updater.update(None, self.files)
        self.assertEqual(self.current()['config.py'], b'DEVICE_ID=""\n')
        self.assertEqual(self.current()['main.py'], self.original['main.py'])

    def test_active_watchdog_prevents_file_changes(self):
        device = types.SimpleNamespace(vid=0x2c7c, pid=0x0903, location='1-1:x.5', device='COM10')
        with patch.object(updater, 'comports', return_value=[device]), \
                patch.object(updater.serial, 'Serial'), patch.object(updater.time, 'sleep'), \
                patch.object(updater, 'query', return_value='False'), patch.object(updater, 'update') as update:
            with self.assertRaisesRegex(RuntimeError, 'Watchdog still active'):
                updater.run('')
            update.assert_not_called()

    def test_failure_still_restarts_device(self):
        device = types.SimpleNamespace(vid=0x2c7c, pid=0x0903, location='1-1:x.5', device='COM10')
        with patch.object(updater, 'comports', return_value=[device]), \
                patch.object(updater.serial, 'Serial') as serial, patch.object(updater.time, 'sleep'), \
                patch.object(updater, 'query', return_value='True'), \
                patch.object(updater, 'update', side_effect=RuntimeError('transfer failed')), \
                self.assertRaisesRegex(RuntimeError, 'transfer failed'):
            updater.run('')
        serial.return_value.__enter__.return_value.write.assert_called_with(b'\x04')

    def test_cleanup_candidates(self):
        from free_space import is_junk
        keep = ['main.py', 'gnss.py', 'gpsnav.py', 'orbits.py', 'aw2023.py',
                'store.py', 'seq.py', 'config.py', 'led.py', 'buffer.txt',
                'battery.py', 'charging.py', 'motion.py', 'httpka.py']
        junk = ['main.py.sleepold', 'main.py.ledold', 'main.py.rebootold',
                'main.py.powerold', 'main.py.smsold', 'main.py.old',
                'gnss.py.powerold', 'gnss.py.old', 'store.py.old',
                'led.py.ledold', 'config.py.ledold', 'config.py.smsold',
                'config.py.powerold', 'config.py.rebootold', 'roam_probe.py',
                'gps.rtcm', 'main.py.zxnew', 'main.py.zxold', 'led.py.install',
                '.zxpending', '.zxadded']
        self.assertFalse([n for n in keep if is_junk(n)])
        self.assertEqual([n for n in junk if not is_junk(n)], [])

    def test_diagnose_missing_modules(self):
        from diagnose import missing_modules
        all_names = [m + '.py' for m in install_new.MODULES]
        self.assertEqual(missing_modules(all_names), [])
        self.assertEqual(missing_modules(['main.py', 'led.py']),
                         [m for m in all_names if m not in ('main.py', 'led.py')])

    def test_compact_source_and_package(self):
        files = updater.package()
        self.assertNotIn('config.py', files)
        self.assertEqual(list(files)[-1], 'main.py')
        self.assertLess(len(updater.compact(files['main.py'])), len(files['main.py']))
        self.assertEqual(updater.compact(b'x=2 # comment\n'), b'x=2\n')


if __name__ == '__main__':
    unittest.main()
