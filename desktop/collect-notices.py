"""Copy installed upstream license notices into a Windows Portable candidate."""
import argparse
from importlib.metadata import distribution
import json
from pathlib import Path
import shutil
import ssl
import sys


ROOT = Path(__file__).resolve().parents[1]
PREFIXES = ('LICENSE', 'LICENCE', 'COPYING', 'NOTICE', 'AUTHORS', 'THIRD-PARTY', 'THIRDPARTY')
UPSTREAM_NOTICES = ROOT/'desktop'/'third-party'


def is_notice(path):
    return path.name.upper().startswith(PREFIXES)


def collect(app):
    docs = app / 'third-party'
    docs.mkdir(exist_ok=True)
    inventory = []

    def add(name, version, paths):
        directory = name.replace('/', '_') + '-' + version
        supplemental = (UPSTREAM_NOTICES/directory.lower()).glob('*')
        files = sorted({p.resolve() for p in (*paths, *supplemental) if p.is_file() and is_notice(p)})
        destination = docs/directory
        entries = []
        for index, path in enumerate(files, 1):
            destination.mkdir(exist_ok=True)
            target = destination / (f'{index:02}-' + path.name)
            shutil.copyfile(path, target)
            entries.append(target.relative_to(app).as_posix())
        inventory.append({'name':name, 'version':version, 'notices':entries})

    for line in (ROOT/'requirements.lock.txt').read_text().splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        name, version = line.split('==')
        package = distribution(name)
        if package.version != version:
            raise ValueError(f'{name} version differs from the runtime lock: {package.version}')
        add(name,version,(package.locate_file(path) for path in (package.files or ()) if is_notice(path)))
    for name in ('pyinstaller', 'setuptools'):
        package = distribution(name)
        add(name,package.version,(package.locate_file(path) for path in (package.files or ()) if is_notice(path)))

    if distribution('pywebview').version != '6.2.1':
        raise ValueError('Review the bundled WebView2 SDK notices before updating pywebview')
    sdk_notices = UPSTREAM_NOTICES/'microsoft-webview2-1.0.3856.49'
    sdk_files = [sdk_notices/'LICENSE.txt', sdk_notices/'NOTICE.txt']
    if not all(path.is_file() for path in sdk_files):
        raise FileNotFoundError('WebView2 SDK notices from NuGet are missing')
    add('Microsoft.Web.WebView2','1.0.3856.49',sdk_files)

    prefix = Path(sys.base_prefix)
    add('CPython', '.'.join(map(str,sys.version_info[:3])), (p for p in prefix.glob('*') if is_notice(p)))
    openssl_version = ssl.OPENSSL_VERSION.split()[1]
    add('OpenSSL',openssl_version,[])
    frontend = ROOT/'frontend'
    lock = json.loads((frontend/'package-lock.json').read_text(encoding='utf-8'))['packages']
    for location, info in sorted(lock.items()):
        if not location.startswith('node_modules/') or info.get('dev') and location != 'node_modules/tailwindcss':
            continue
        package_dir = frontend/location
        meta = json.loads((package_dir/'package.json').read_text(encoding='utf-8'))
        if meta['version'] != info['version']:
            raise ValueError(f"{meta['name']} differs from the frontend lock")
        add(meta['name'],meta['version'],(path for path in package_dir.iterdir() if is_notice(path)))

    (docs/'inventory.json').write_text(json.dumps(inventory,indent=2)+'\n',encoding='utf-8')
    lines = ['TG Radar third-party notices', '', 'The subfolders contain verbatim notices from the installed distributions.',
             'The inventory includes conservative Python and frontend lockfile entries plus build tooling.',
             'An empty notices list means that no matching notice file was available in the local installation.',
             '', 'Review before public redistribution:',
             '- Microsoft WebView2 SDK 1.0.3856.49 notices match the assemblies and loaders bundled with pywebview 6.2.1.',
             '  https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49',
             '- SQLite is dedicated to the public domain: https://www.sqlite.org/copyright.html',
             '- Review Microsoft Visual C++ redistributable DLLs against the applicable Microsoft terms.',
             '  https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files',
             '- proxy_tools 0.1.0: upstream code and the bundled copyright notice say BSD; PyPI release metadata says MIT.',
             '  https://github.com/jtushman/proxy_tools/blob/ccd35a569b95bec271a59890780c7821756c548a/LICENSE.txt',
             '- react-remove-scroll-bar 2.3.8: npm declares MIT and omits the copyright notice. See the upstream license file.',
             '  https://github.com/theKashey/react-remove-scroll-bar/blob/7301c160fda44cb8cf2b9fdfde61efad35736196/LICENSE',
             '- Check PyInstaller bootloader exception and license terms for bundled dependencies.',
             '  https://pyinstaller.org/en/stable/license.html',
             '- Verify any upstream notices missing from inventory.json.', '']
    (app/'THIRD-PARTY-NOTICES.txt').write_text('\n'.join(lines),encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('app',type=Path)
    app = parser.parse_args().app.resolve()
    if not (app/'TG Radar.exe').is_file():
        parser.error('Expected a TG Radar Portable output folder')
    collect(app)
