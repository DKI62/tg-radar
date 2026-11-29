from io import BytesIO, TextIOWrapper
from pathlib import Path
import sys
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, get_ident
import unittest
from unittest.mock import MagicMock, Mock, patch

from desktop import main
from tg_radar.database import Database


class DesktopDiagnosticTests(unittest.TestCase):
    def test_windowed_startup_and_redirected_diagnostics_preserve_unicode(self):
        message = 'WebView2 · Путь с пробелами / пример — 🚦'
        buffer = BytesIO()
        with TextIOWrapper(buffer, encoding='cp1252') as redirected:
            with patch.object(sys, 'stderr', redirected), patch.object(sys, 'stdout', None):
                main.configure_diagnostic_streams()
                try:
                    main.report_error(message, False)
                    sys.stderr.flush()
                    self.assertEqual(buffer.getvalue().decode('utf-8').strip(), message)
                    self.assertEqual(sys.stdout.encoding, 'utf-8')
                    print(message)
                finally:
                    sys.stdout.close()


class DesktopCloseTests(unittest.TestCase):
    def setUp(self):
        self.window = MagicMock()
        self.window.events.closed.is_set.return_value = False
        self.bridge = Mock()
        self.received = Event()
        self.finished = Event()
        self.window.evaluate_js.side_effect = self.evaluate
        self.window.destroy.side_effect = self.finished.set
        closing = self.window.events.closing
        main.install_safe_close(self.window, self.bridge)
        self.on_close = closing.__iadd__.call_args.args[0]

    def evaluate(self, _script, callback=None):
        if callback:
            self.answer = callback
            self.received.set()

    def test_browser_cache_retries_a_sharing_violation_after_webview_closes(self):
        sharing = PermissionError("Synthetic WebView2 file lock")
        sharing.winerror = 32
        cache = Mock()
        cache.cleanup.side_effect = [sharing, None]
        with patch.object(main.time, 'sleep') as delay:
            main.cleanup_browser_cache(cache)
        self.assertEqual(cache.cleanup.call_count, 2)
        delay.assert_called_once_with(0.25)

    def test_browser_cache_does_not_hide_other_cleanup_errors(self):
        denied = PermissionError("Synthetic permission failure")
        denied.winerror = 5
        cache = Mock()
        cache.cleanup.side_effect = denied
        with self.assertRaises(PermissionError):
            main.cleanup_browser_cache(cache)

    def test_native_messages_use_the_shared_dictionary(self):
        self.assertEqual(main.native_text("en", "TG Radar · Офлайн-демо"), "TG Radar · Offline demo")
        self.assertEqual(main.native_text("ru", "TG Radar · Офлайн-демо"), "TG Radar · Офлайн-демо")

    def test_duplicate_close_while_waiting_then_shutdown_and_destroy_once(self):
        caller = get_ident()
        threads = []
        self.bridge._shutdown.side_effect = lambda: threads.append(get_ident())
        self.assertIs(self.on_close(), False)
        self.assertTrue(self.received.wait(2))
        self.assertIs(self.on_close(), False)
        self.bridge._shutdown.assert_not_called()
        self.answer(True)
        self.assertTrue(self.finished.wait(2))
        self.assertIs(self.on_close(), True)
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], caller)
        self.window.destroy.assert_called_once()

    def test_failed_shutdown_leaves_window_open_and_resumes_ui(self):
        tools = Path(__file__).resolve().parents[1] / '.tools'
        with TemporaryDirectory(dir=tools) as isolated:
            db = Database(Path(isolated), timeout=0.05)
            db.initialize()

            def write_during_shutdown():
                with db.connection(write=True) as conn:
                    conn.execute("INSERT INTO preferences VALUES ('synthetic', '42')")

            self.bridge._shutdown.side_effect = write_during_shutdown
            lock = sqlite3.connect(db.path, isolation_level=None)
            try:
                lock.execute('BEGIN IMMEDIATE')
                with (
                    patch.object(main, 'stored_language', return_value='ru'),
                    patch.object(main, 'report_error', side_effect=lambda *_, **__: self.finished.set()) as report,
                ):
                    self.assertIs(self.on_close(), False)
                    self.assertTrue(self.received.wait(5))
                    self.assertIs(self.on_close(), False)
                    self.answer(True)
                    self.assertTrue(self.finished.wait(5))
                    self.window.destroy.assert_not_called()
                    self.window.evaluate_js.assert_called_with('window.__tgCancelClose?.()')
                    report.assert_called_once()
                    self.assertIn('База занята.', report.call_args.args[0])
                    self.assertIsNone(lock.execute("SELECT value FROM preferences WHERE key='synthetic'").fetchone())
            finally:
                lock.close()
            write_during_shutdown()
            with db.connection() as conn:
                self.assertEqual(conn.execute("SELECT value FROM preferences WHERE key='synthetic'").fetchone()[0], '42')

