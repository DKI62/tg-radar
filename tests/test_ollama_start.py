"""The server launcher is exercised with fakes; no local service is contacted."""
import threading
import unittest
from unittest.mock import MagicMock, patch

from tg_radar.ai.service import AIService
from tg_radar.database import DataError


class OllamaStartTests(unittest.TestCase):
    def setUp(self):
        self.ai = AIService.__new__(AIService)
        self.ai._guard = threading.RLock()
        self.ai._ollama_server = {'status': 'starting', 'error': None}
        self.ai._ollama_process = None

    def test_version_probe_uses_the_bounded_ollama_transport(self):
        with patch('tg_radar.ai.service.Transport') as transport:
            request = transport.return_value.request
            request.return_value = {'version': 'fixture'}
            self.assertTrue(self.ai._ollama_ready())
            self.assertEqual(request.call_args.args[:3], ('ollama', '/api/version', None))
            self.assertEqual(request.call_args.kwargs, {'timeout': 1})
            request.return_value = []
            self.assertFalse(self.ai._ollama_ready())

    def test_existing_server_is_not_started_again(self):
        with patch.object(self.ai, '_ollama_ready', return_value=True), patch('tg_radar.ai.service.subprocess.Popen') as popen:
            self.ai._start_ollama_worker()
        popen.assert_not_called()
        self.assertEqual(self.ai._ollama_server['status'], 'external')

    def test_missing_installation_reports_error(self):
        with patch.object(self.ai, '_ollama_ready', return_value=False), patch('pathlib.Path.is_file', return_value=False), patch('tg_radar.ai.service.subprocess.Popen') as popen:
            self.ai._start_ollama_worker()
        popen.assert_not_called()
        self.assertEqual(self.ai._ollama_server['status'], 'error')
        self.assertIn('не найдена', self.ai._ollama_server['error'])

    def test_launch_uses_fixed_command_and_waits_for_server(self):
        process = MagicMock()
        process.poll.return_value = None
        with patch.object(self.ai, '_ollama_ready', side_effect=[False, False, True]), patch('pathlib.Path.is_file', return_value=True), patch('tg_radar.ai.service.subprocess.Popen', return_value=process) as popen:
            self.ai._start_ollama_worker()
        self.assertEqual(popen.call_args.args[0][1:], ['serve'])
        self.assertTrue(popen.call_args.args[0][0].lower().endswith('ollama.exe'))
        self.assertNotIn('shell', popen.call_args.kwargs)
        self.assertEqual(self.ai._ollama_server['status'], 'ready')

    def test_stop_only_terminates_the_process_owned_by_tg_radar(self):
        self.ai._ollama_server={'status':'external','error':None}
        self.ai._connections={'ollama':'available'}
        with patch.object(self.ai,'_busy',return_value=False), patch.object(self.ai,'state',return_value={}):
            with self.assertRaises(DataError):
                self.ai._stop_ollama()
            process=MagicMock()
            process.poll.return_value=None
            self.ai._ollama_process=process
            self.ai._stop_ollama()
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(5)
        self.assertIsNone(self.ai._ollama_process)

    def test_process_exit_is_reported(self):
        process = MagicMock()
        process.poll.return_value = 1
        with patch.object(self.ai, '_ollama_ready', return_value=False), patch('pathlib.Path.is_file', return_value=True), patch('tg_radar.ai.service.subprocess.Popen', return_value=process):
            self.ai._start_ollama_worker()
        self.assertEqual(self.ai._ollama_server['status'], 'error')

    def test_retry_waits_for_owned_process_instead_of_starting_again(self):
        process = MagicMock()
        process.poll.return_value = None
        self.ai._ollama_process = process
        with patch.object(self.ai, '_ollama_ready', side_effect=[False, True]), patch('pathlib.Path.is_file', return_value=False), patch('tg_radar.ai.service.subprocess.Popen') as popen:
            self.ai._start_ollama_worker()
        popen.assert_not_called()
        self.assertEqual(self.ai._ollama_server['status'], 'ready')


if __name__ == '__main__':
    unittest.main()
