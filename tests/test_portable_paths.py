import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from tg_radar import paths
from tg_radar.database import Database
from tg_radar.secure_store import SecretStore
from tg_radar.service import DataService


class PortableProfileTests(unittest.TestCase):
    def test_source_data_root_ignores_cwd_and_localappdata(self):
        cwd = Path.cwd()
        with TemporaryDirectory(dir=ROOT / '.tools') as outside, patch.dict(os.environ, {'LOCALAPPDATA': outside}):
            try:
                os.chdir(outside)
                self.assertEqual(paths.portable_data_directory(), ROOT / 'data')
            finally:
                os.chdir(cwd)

    def test_packaged_profile_follows_executable(self):
        with patch.object(sys, 'frozen', True, create=True):
            for install in (ROOT / 'first', ROOT / 'second'):
                with patch.object(sys, 'executable', str(install / 'TG-Radar.exe')):
                    self.assertEqual(paths.portable_data_directory(), install / 'data')

    def test_preferences_and_demo_history_survive_restart_and_relocation(self):
        with TemporaryDirectory(dir=ROOT / '.tools') as workspace, patch.object(sys, 'frozen', True, create=True):
            original = Path(workspace) / 'before'
            original.mkdir()
            moved = original.with_name('after')
            with patch.object(sys, 'executable', str(original / 'TG-Radar.exe')):
                profile = paths.prepare_data_directory(paths.portable_data_directory())
                service = DataService(Database(profile), demo=True)
                snapshot = service.snapshot()
                service.execute({'contractVersion': 1, 'requestId': 'portable-prefs',
                                 'revision': snapshot['revision'],
                                 'action': {'type': 'prefs', 'patch': {'fontSize': 21}}})
                reopened = DataService(Database(profile), demo=True).snapshot()
                self.assertEqual(reopened['preferences']['fontSize'], 21)
                if os.name == 'nt':
                    SecretStore(profile).write({'session': 'synthetic'})
            original.rename(moved)
            with patch.object(sys, 'executable', str(moved / 'TG-Radar.exe')):
                profile = paths.prepare_data_directory(paths.portable_data_directory())
                after = DataService(Database(profile), demo=True).snapshot()
                self.assertEqual(after['preferences']['fontSize'], 21)
                self.assertEqual([item['id'] for item in after['items']],
                                 [item['id'] for item in reopened['items']])
                if os.name == 'nt':
                    self.assertEqual(SecretStore(profile).read(), {'session': 'synthetic'})

    def test_write_error_is_not_silently_redirected(self):
        with TemporaryDirectory(dir=ROOT / '.tools') as workspace:
            profile = Path(workspace) / 'data'
            with patch.object(paths, 'TemporaryFile', side_effect=PermissionError('denied')) as probe:
                with self.assertRaises(PermissionError):
                    paths.prepare_data_directory(profile)
            probe.assert_called_once_with(dir=profile)
