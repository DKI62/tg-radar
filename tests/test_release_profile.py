"""Release behavior with isolated profiles and no network."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from desktop.main import stored_language
from tg_radar.bridge import DemoBridge


class ReleaseProfileTests(unittest.TestCase):
    def test_first_run_and_step_survive_restart(self):
        with TemporaryDirectory() as directory:
            profile = Path(directory)
            bridge = DemoBridge(profile, welcome=True)
            first = bridge.get_data_snapshot()['data']
            self.assertEqual(first['preferences']['welcomeStep'], 'start')
            for key in ('items', 'collections', 'sources'):
                self.assertEqual(first[key], [], key)
            engine = bridge.get_pipeline_state(0)['data']
            self.assertEqual(engine['settings']['interestProfiles'], [])
            self.assertEqual(engine['jobs'], [])
            self.assertEqual(stored_language(bridge), 'ru')
            reply = bridge.apply_data_action({'contractVersion': 1, 'revision': first['revision'],
                'requestId': uuid4().hex, 'action': {'type': 'prefs', 'patch': {'welcomeStep': 'interests', 'language': 'en'}}})
            self.assertTrue(reply['ok'], reply)
            reopened = DemoBridge(profile, welcome=True)
            settings = reopened.get_data_snapshot()['data']['preferences']
            self.assertEqual(settings['welcomeStep'], 'interests')
            self.assertEqual(settings['language'], 'en')
            self.assertEqual(stored_language(reopened), 'en')

    def test_offline_demo_blocks_connections_before_services_are_initialized(self):
        with TemporaryDirectory() as directory:
            demo = DemoBridge(Path(directory), demo=True, offline=True)
            for operation in (demo.start_source_scan, demo.telegram_action, demo.configure_ai,
                              demo.discover_ai_models, demo.start_ai_analysis, demo.pipeline_command):
                self.assertEqual(operation({})['error']['code'], 'DEMO_OFFLINE')
            self.assertIsNone(demo._service)
            snapshot = demo.get_data_snapshot()['data']
            self.assertTrue(snapshot['offlineDemo'])
            try:
                with patch.dict(os.environ, {'OPENROUTER_API_KEY': 'synthetic-test-value'}):
                    self.assertFalse(demo.get_ai_state()['data']['configured'])
            finally:
                demo._shutdown()
            examples = {item['id']:item for item in snapshot['items'] if item['id'].startswith('offline-case-')}
            self.assertEqual(len(examples),9)
            self.assertTrue(examples['offline-case-model']['digestSelected'])
            self.assertEqual(examples['offline-case-ambiguous']['reviewStatus'],'needs_review')
            self.assertEqual(examples['offline-case-error']['pipeline']['status'],'failed')
            result = demo.get_ai_result('offline-case-model')['data']['latest']
            self.assertEqual(result['schema_version'],5)
            self.assertTrue(result['result']['demo_fixture'])
            self.assertFalse(result.get('stale', False))
            self.assertTrue(result['result']['demo_summary_en'])
            another = DemoBridge(Path(directory), demo=True, offline=True)
            with another._data().database.connection() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM ai_results WHERE provider='demo'").fetchone()[0],8)
                self.assertIsNone(conn.execute('PRAGMA foreign_key_check').fetchone())
            demo._shutdown()
            another._shutdown()
