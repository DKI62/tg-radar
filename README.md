# TG Radar

<img src="frontend/src/assets/tg-radar.png" width="80" height="80" alt="TG Radar">

[Русский](README.ru.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE) · [Releases](https://github.com/DKI62/tg-radar/releases)

TG Radar is a portable Windows app that collects, filters and analyzes publications according to your interests. It supports selected Telegram channels, public RSS 2.0 and Atom feeds, and GitHub Releases.

![Overview and Reader in the offline demo](assets/screenshots/overview.png)

*Overview and Reader with synthetic data from the offline demo.*

## From sources to a digest

1. In **Sources**, add feeds and GitHub repositories. For Telegram, get your own API ID and hash at [my.telegram.org](https://my.telegram.org), sign in from TG Radar, and select channels. Click **Collect news**.
2. In **Settings → Interests**, describe the topics you want, set priorities and exclusions, and add positive or negative examples. The local prefilter screens obvious noise and prioritizes publications for AI analysis. A low preliminary score alone does not exclude a publication from AI analysis.
3. Read the available original in Reader, organize material in **Collections**, and resolve ambiguous results in **Review**. In **Digest**, choose brief or full context and use **Copy for analysis** or export Markdown or JSON.

| Offline demo — Interests | Offline demo — Digest |
| --- | --- |
| ![Interest profiles in the offline demo](assets/screenshots/interests.png) | ![Digest and export controls in the offline demo](assets/screenshots/digest.png) |

## AI analysis and routing

Use **AI Control Center → Providers** to check connections, then **Processing → Start AI analysis** to run a selected batch. Ollama requires a separate local service and model. TG Radar’s **Auto Free** mode uses OpenRouter models with confirmed zero pricing, with optional fallback to Ollama. Budget mode requires explicit authorization and applies request cost limits. Groq, Google Gemini, an existing OmniRoute gateway and compatible HTTPS APIs are available for manual selection. Provider quotas, costs and model capabilities vary.

- The utility index uses **relevance (45%)**, **practical value (35%)** and **information gain (20%)**. Reader shows the criteria, route and reason. Human decisions remain available.
- AI responses undergo strict JSON validation, and quotes are checked against the saved source. Unsupported output can be sent for review. Independent fact-checking goes beyond confirming that a quote appears in the source.
- Output budgets adapt to model limits and previous responses. Only eligible routes can retry a truncated response, within the applicable limits. A failed reanalysis preserves the previous result.
- SQLite keeps the queue and results across restarts. **Processing** supports pausing, resuming and stopping after the current task. Cloud analysis requires explicit consent and sends bounded source excerpts and interest context.

| Offline demo — Providers | Offline demo — Sources |
| --- | --- |
| ![Available provider settings with no accounts configured](assets/screenshots/providers.png) | ![Telegram and public feed settings in the offline demo](assets/screenshots/sources.png) |

## Architecture

```mermaid
flowchart LR
    Sources["Telegram · RSS/Atom · GitHub Releases"] --> Collect["Python collectors"]
    Collect --> Store[("Portable SQLite")]
    Store --> Filter["Local prefilter and persistent queue"]
    Filter --> AI["AI Engine · Ollama or cloud"]
    AI --> Checks["JSON · quotes · utility"]
    Checks --> Store
    UI["React · TypeScript · Windows WebView2"] <--> Bridge["Restricted pywebview bridge"]
    Bridge <--> Store
    Bridge --> Filter
```

The frontend uses React, TypeScript, Vite and Tailwind. Python handles collection and persistence, with Telethon for Telegram. `backend/` contains collection, migrations and AI. `frontend/` contains the UI and browser tests. `desktop/` contains the WebView2 launcher and PyInstaller packaging. `tests/` contains the Python regression suite.

## Windows Portable

[**Download TG Radar**](https://github.com/DKI62/tg-radar/releases)

The prebuilt package runs without installing Python or Node.js.

**System requirements:**

- Windows 10/11 x64.
- [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section).
- [Microsoft Visual C++ Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist), if needed.

Extract the entire archive to a writable NTFS folder and launch `TG Radar.exe`. To try the app without signing in or providing API keys, use `Offline demo.cmd`.

Your profile, settings, and history are stored locally in `data/` next to the app. Windows DPAPI protects API keys and the Telegram session.

## Build from source

Use Python 3.12 and Node.js 20.19.x, 22.13+ on the 22.x line, or 24+. Install dependencies from the project root in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
Push-Location frontend
npm ci
npm run build
Pop-Location
.\start-local.ps1 -OfflineDemo
```

Run `.\start-local.ps1` for the working profile. If the Windows `py` launcher is absent, use `python -m venv .venv` after confirming Python 3.12. The demo runs with the built UI. Recreate the virtual environment after moving a source checkout.

To package Portable, install the build dependencies and run the existing build script.

```powershell
.\.venv\Scripts\python.exe -m pip install -r desktop\requirements-build.txt
powershell -NoProfile -File desktop\build-portable.ps1
```

## Testing

```powershell
New-Item -ItemType Directory -Force .tools | Out-Null
.\.venv\Scripts\python.exe -m unittest discover -s tests
Push-Location frontend
npm run typecheck
npm run lint
npm run test
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Split-Path (Get-Location).Path -Parent) '.tools\playwright'
npx playwright install chromium
npm run test:e2e
Pop-Location
.\start-local.ps1 -Smoke
```

The E2E server uses loopback ports 5173 and 8766. Tests create isolated synthetic profiles. The smoke flag checks launcher imports and the built UI entry point. Use the offline demo for a native WebView2 check.

The project passed 493 automated checks:

- Python — 302 tests.
- Vitest — 136 tests.
- Playwright — 55 scenarios.

TypeScript, ESLint, the production build, and application startup on Windows were also checked.

TG Radar v0.1.0 is an early version under active development and may contain bugs. The interface supports Russian and English, and AI summaries are currently generated in Russian. Users should verify AI analysis results.

## License

The source code of TG Radar is licensed under the [MIT License](LICENSE).
