from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'desktop'))
from tg_radar.bridge import DemoBridge
from main import frontend_entry


class BridgeTests(unittest.TestCase):
    def test_public_surface_is_exact_allowlist(self):
        self.assertEqual([name for name in dir(DemoBridge()) if not name.startswith('_')], ['apply_data_action', 'cancel_ai_analysis', 'cancel_source_scan', 'configure_ai', 'configure_pipeline', 'discover_ai_models', 'get_ai_result', 'get_ai_state', 'get_app_info', 'get_data_snapshot', 'get_discoveries_page', 'get_discovery', 'get_pipeline_state', 'get_runtime_status', 'get_source_scan', 'get_telegram_state', 'manage_publications', 'pipeline_command', 'preview_ai_batch', 'start_ai_analysis', 'start_source_scan', 'telegram_action'])

    def test_app_contract(self):
        self.assertEqual(DemoBridge().get_app_info(), {'name': 'TG Radar', 'version': '0.1.0', 'mode': 'local'})

    def test_runtime_contract(self):
        self.assertEqual(DemoBridge().get_runtime_status(), {'engine': 'Windows WebView2', 'integrations': 'disconnected'})

    def test_methods_accept_no_untrusted_arguments(self):
        with self.assertRaises(TypeError):
            DemoBridge().get_app_info('untrusted')

    def test_missing_build_is_actionable(self):
        with TemporaryDirectory() as directory, self.assertRaisesRegex(FileNotFoundError, 'npm run build'):
            frontend_entry(Path(directory))

    def test_local_build_exists(self):
        self.assertTrue(frontend_entry().is_file())


if __name__ == '__main__':
    unittest.main()
