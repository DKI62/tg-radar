"""Native local Telegram/RSS/GitHub reader with user-initiated collection."""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
import threading
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from tg_radar.bridge import DemoBridge  # noqa: E402
from tg_radar.database import DataError  # noqa: E402
from tg_radar.paths import portable_data_directory, prepare_data_directory  # noqa: E402


def frontend_entry(root: Path = ROOT) -> Path:
    bundle = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else root
    entry = bundle / 'frontend' / 'dist' / 'index.html'
    if not entry.is_file():
        raise FileNotFoundError('UI build missing. Run: cd frontend; npm ci; npm run build')
    return entry


@lru_cache(maxsize=1)
def english_messages() -> dict[str, str]:
    bundle = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else ROOT
    return json.loads((bundle / 'frontend' / 'src' / 'i18n' / 'en.json').read_text(encoding='utf-8'))


def native_text(language: str, message: str) -> str:
    return english_messages().get(message, message) if language == 'en' else message


def stored_language(bridge) -> str:
    try:
        service = bridge._data()
        with service.database.connection() as conn:
            row = conn.execute("SELECT value FROM preferences WHERE key='language'").fetchone()
            return 'en' if row and json.loads(row[0]) == 'en' else 'ru'
    except DataError:
        return 'ru'


def report_error(message: str, show_dialog: bool, *, language: str = 'ru') -> None:
    print(message, file=sys.stderr)
    if show_dialog and sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, native_text(language, 'TG Radar · Запуск'), 0x10)


def install_safe_close(window, bridge):
    allowed = False
    checking = False
    state_lock = threading.Lock()

    def failed(stage, error):
        # Report the stage and type without logging values from bridge or SQLite.
        print(f'TG Radar close: {stage} ({type(error).__name__})', file=sys.stderr)
        try:
            window.evaluate_js('window.__tgCancelClose?.()')
        except Exception as restore_error:
            print(f'TG Radar close: UI restore ({type(restore_error).__name__})', file=sys.stderr)
        message = (str(error) if isinstance(error, DataError)
                   else 'Не удалось подтвердить сохранение.' if stage == 'frontend'
                   else 'Не удалось завершить фоновые операции.' if stage == 'backend'
                   else 'Данные сохранены, но не удалось закрыть окно.')
        language = stored_language(bridge)
        retry = 'Окно оставлено открытым. Повторите закрытие.'
        report_error(f'{native_text(language, message)} {native_text(language, retry)}', True, language=language)

    def prepare_close():
        nonlocal allowed, checking
        answer = None
        acknowledged = threading.Event()

        def on_result(value):
            nonlocal answer
            answer = value
            acknowledged.set()

        stage = 'frontend'
        try:
            # The WebView2 callback only acknowledges. Shutdown and destroy must run
            # outside the WebMessageReceived handler on the UI thread.
            window.evaluate_js(
                "Promise.resolve(window.__tgPrepareClose ? window.__tgPrepareClose() "
                ": document.documentElement.dataset.dataPending !== 'true')",
                callback=on_result,
            )
            if not acknowledged.wait(30) or (answer is not True and answer is not False):
                raise RuntimeError('Frontend did not confirm its storage state')
            if answer is False:
                return  # The frontend keeps the edits and shows the specific write error.
            stage = 'backend'
            bridge._shutdown()
            stage = 'window'
            with state_lock:
                allowed = True
            window.destroy()
        except Exception as error:
            with state_lock:
                allowed = False
            if window.events.closed.is_set():
                print(f'TG Radar close: {stage} ({type(error).__name__}, window already closed)',
                      file=sys.stderr)
            else:
                failed(stage, error)
        finally:
            with state_lock:
                checking = False

    def can_close():
        nonlocal checking
        with state_lock:
            if allowed:
                return True
            if checking:
                return False
            checking = True
        threading.Thread(target=prepare_close, name='TG-Radar-close', daemon=True).start()
        return False

    window.events.closing += can_close


def cleanup_browser_cache(cache: TemporaryDirectory) -> None:
    for attempt in range(5):
        try:
            cache.cleanup()
            return
        except OSError as error:
            if getattr(error, 'winerror', None) not in (32, 33):
                raise
            if attempt == 4:
                print('TG Radar: WebView2 is still using its temporary cache.', file=sys.stderr)
                return
            # The browser child process may release its last handles after webview.start returns.
            time.sleep(0.25)


def configure_diagnostic_streams() -> None:
    for name in ('stdout', 'stderr'):
        stream = getattr(sys, name)
        if stream is None:
            # In a windowed build pywebview would otherwise open this stream in the ANSI code page.
            setattr(sys, name, open(os.devnull, 'w', encoding='utf-8'))
        elif hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')


def main() -> int:
    configure_diagnostic_streams()
    parser = argparse.ArgumentParser(description='TG Radar · public-source reader desktop')
    parser.add_argument('--smoke', action='store_true', help='Check build and bridge without opening a window')
    parser.add_argument('--data-dir', type=Path, help='Isolated profile for local acceptance tests; never exposed to JS')
    parser.add_argument('--offline-demo', action='store_true', help='Use a separate offline demo profile')
    parser.add_argument('--demo', action='store_true', help='Explicit developer demo; requires a separate --data-dir')
    args = parser.parse_args()
    if args.offline_demo and (args.data_dir or args.demo):
        parser.error('--offline-demo uses a separate built-in profile')
    if args.demo and not args.data_dir:
        parser.error('--demo requires a separate --data-dir')
    try:
        entry = frontend_entry()
        import webview
        if args.smoke:
            print({'entry': str(entry), 'app': DemoBridge().get_app_info(), 'pywebview': 'imported'})
            return 0
        if sys.platform != 'win32':
            print('This launcher requires Windows and Microsoft WebView2.', file=sys.stderr)
            return 1
        # pywebview serves local assets on its private random loopback port.
        # Nothing listens on a public interface. No remote URLs are accepted.
        # Only user-triggered Markdown/JSON Blob exports are produced by this UI.
        # WebView2 presents its native Save As dialog; no filesystem bridge exists.
        webview.settings['ALLOW_DOWNLOADS'] = True
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = False
        directory = args.data_dir or portable_data_directory()
        if args.offline_demo:
            directory = (directory.with_name('demo-data') if getattr(sys, 'frozen', False)
                         else ROOT / '.tools' / 'demo-data')
        try:
            directory = prepare_data_directory(directory)
        except Exception:
            report_error(f'Не удалось открыть каталог данных {directory}. Проверьте права записи и поддержку разрешений NTFS.',
                         True)
            return 1
        bridge = DemoBridge(directory, demo=args.demo or args.offline_demo, offline=args.offline_demo,
                            welcome=not (args.demo or args.offline_demo))
        bridge._data()
        if args.demo or args.offline_demo:
            demo = bridge.configure_pipeline({'showDemo': True})
            if not demo['ok']:
                report_error(demo['error']['message'], True)
                return 1
        window = webview.create_window(
            native_text(stored_language(bridge), 'TG Radar · Офлайн-демо' if args.offline_demo else 'TG Radar · Локальный читатель'),
            str(entry), js_api=bridge,
            width=1600, height=950, min_size=(800, 600), background_color='#11151B',
            text_select=True,
        )
        # No article-generated anchors or remote content are rendered by this UI.
        # Defense in depth blocks any accidental anchor navigation in the window.
        def block_navigation() -> None:
            window.run_js("document.addEventListener('click', e => { if(e.target.closest?.('a')) e.preventDefault(); }, true)")
        window.events.loaded += block_navigation
        install_safe_close(window, bridge)
        # The isolated browser cache is separate from SQLite and from credentials.
        browser_cache = TemporaryDirectory(prefix='webview-', dir=directory)
        try:
            bundle = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else ROOT
            webview.start(gui='edgechromium', debug=False, private_mode=True,
                          icon=str(bundle / 'desktop' / 'tg-radar.ico'),
                          storage_path=browser_cache.name, user_agent='Mozilla/5.0 TG-Radar-Native/1.0')
        finally:
            cleanup_browser_cache(browser_cache)
        return 0
    except DataError as exc:
        report_error(str(exc), not args.smoke)
        return 1
    except (ImportError, FileNotFoundError) as exc:
        report_error(f'TG Radar cannot start: {exc}\nInstall the project dependencies and build the frontend.', not args.smoke)
        return 1
    except Exception as exc:
        report_error(f'TG Radar cannot open WebView2: {exc}\nInstall Microsoft Edge WebView2 Evergreen Runtime, then retry. Browser development: cd frontend; npm run dev', not args.smoke)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
