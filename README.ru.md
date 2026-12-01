# TG Radar

<img src="frontend/src/assets/tg-radar.png" width="80" height="80" alt="TG Radar">

[English](README.md) · [Список изменений](CHANGELOG.md) · [Лицензия MIT](LICENSE) · [Релизы](https://github.com/DKI62/tg-radar/releases)

TG Radar — портативное Windows-приложение для сбора, фильтрации и анализа публикаций по вашим интересам. Поддерживаются выбранные Telegram-каналы, публичные ленты RSS 2.0 и Atom, а также GitHub Releases.

![Обзор и Reader в офлайн-демо](assets/screenshots/overview.png)

*Обзор и Reader на синтетических данных офлайн-демо.*

## От источника к дайджесту

1. В разделе **Источники** добавьте ленты и репозитории GitHub. Для Telegram получите собственные API ID и hash на [my.telegram.org](https://my.telegram.org), войдите из TG Radar и выберите каналы. Нажмите **Собрать новости**.
2. В **Настройки → Интересы** опишите нужные темы, задайте приоритеты и исключения, добавьте положительные или отрицательные примеры. Локальный фильтр отсеивает очевидный шум и определяет приоритет публикаций для AI-анализа. Низкая предварительная оценка сама по себе не исключает публикацию из анализа.
3. Читайте доступный оригинал в Reader, сохраняйте материалы в **Коллекции** и разбирайте неоднозначные результаты в разделе **На проверку**. В **Дайджесте** выберите краткую сводку или полный контекст и нажмите **Копировать для разбора** либо экспортируйте Markdown или JSON.

| Офлайн-демо — интересы | Офлайн-демо — дайджест |
| --- | --- |
| ![Профили интересов в офлайн-демо](assets/screenshots/interests.png) | ![Дайджест и экспорт в офлайн-демо](assets/screenshots/digest.png) |

## AI-анализ и маршрутизация

Проверьте подключения в **AI Control Center → Провайдеры**, затем откройте **Обработка → Запустить AI-анализ** для выбранной партии. Для Ollama нужны локальный сервис и модель. Режим **Auto Free** в TG Radar использует модели OpenRouter с подтверждённой нулевой ценой и допускает резервное переключение на Ollama. Режим с бюджетом требует отдельного разрешения и ограничивает стоимость запросов. Groq, Google Gemini, существующий шлюз OmniRoute и совместимые HTTPS API доступны при ручном выборе. Квоты, стоимость и возможности зависят от провайдера.

- Индекс полезности учитывает **соответствие интересам (45%)**, **практическую ценность (35%)** и **информативность (20%)**. Reader показывает критерии, маршрут и его причину. Решение можно принять вручную.
- Ответы AI проходят строгую проверку JSON, а цитаты сверяются с сохранённым источником. Неподкреплённый вывод может попасть на ручную проверку. Независимая проверка фактов требует большего, чем сверка цитат с источником.
- Выходной бюджет адаптируется к ограничениям модели и предыдущим ответам. Повтор оборванного запроса разрешён только для подходящих маршрутов в пределах лимитов. Неудачный повторный анализ сохраняет предыдущий результат.
- Очередь и результаты сохраняются в SQLite между запусками. В разделе **Обработка** доступны пауза, продолжение и остановка после текущего задания. Для облачной обработки требуется явное согласие. Она передаёт ограниченные фрагменты источника и контекст интересов.

| Офлайн-демо — провайдеры | Офлайн-демо — источники |
| --- | --- |
| ![Настройки провайдеров без подключённых аккаунтов](assets/screenshots/providers.png) | ![Настройки Telegram и публичных лент в офлайн-демо](assets/screenshots/sources.png) |

## Архитектура

```mermaid
flowchart LR
    Sources["Telegram · RSS/Atom · GitHub Releases"] --> Collect["Сборщики Python"]
    Collect --> Store[("Портативная SQLite")]
    Store --> Filter["Локальный фильтр и сохраняемая очередь"]
    Filter --> AI["AI Engine · Ollama или облако"]
    AI --> Checks["JSON · цитаты · полезность"]
    Checks --> Store
    UI["React · TypeScript · Windows WebView2"] <--> Bridge["Ограниченный bridge pywebview"]
    Bridge <--> Store
    Bridge --> Filter
```

Frontend использует React, TypeScript, Vite и Tailwind. Python отвечает за сбор и хранение, Telethon — за Telegram. В `backend/` находятся сбор, миграции и AI. В `frontend/` — интерфейс и браузерные тесты. В `desktop/` — запуск WebView2 и упаковка PyInstaller. В `tests/` — регрессия Python.

## Windows Portable

[**Скачать TG Radar**](https://github.com/DKI62/tg-radar/releases)

Для запуска готовой сборки не требуется установка Python и Node.js.

**Системные требования:**

- Windows 10/11 x64.
- [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section).
- [Microsoft Visual C++ Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) при необходимости.

Распакуйте архив целиком в доступный для записи каталог NTFS и запустите `TG Radar.exe`. Для знакомства с приложением без авторизации и API-ключей используйте `Offline demo.cmd`.

Пользовательский профиль, настройки и история хранятся локально в `data/` рядом с приложением. API-ключи и Telegram-сессия защищены средствами Windows DPAPI.

## Сборка из исходников

Нужны Python 3.12 и Node.js 20.19.x, 22.13+ в ветке 22.x или 24+. Выполните команды из корня проекта в PowerShell.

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

Для рабочего профиля запустите `.\start-local.ps1`. При отсутствии лаунчера `py` используйте `python -m venv .venv`, убедившись, что установлена версия 3.12. Демо использует собранный интерфейс. После переноса исходников создайте виртуальное окружение заново.

Для упаковки Portable установите зависимости сборки и запустите скрипт.

```powershell
.\.venv\Scripts\python.exe -m pip install -r desktop\requirements-build.txt
powershell -NoProfile -File desktop\build-portable.ps1
```

## Тестирование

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

E2E-сервер использует локальные порты 5173 и 8766. Тесты создают изолированные синтетические профили. Параметр `-Smoke` проверяет импорты и наличие собранного интерфейса. Для проверки нативного WebView2 откройте офлайн-демо.

Проект прошёл 493 автоматические проверки:

- Python — 302 теста.
- Vitest — 136 тестов.
- Playwright — 55 сценариев.

Также выполнены проверки TypeScript, ESLint, production-сборки и запуска приложения в Windows.

TG Radar v0.1.0 — ранняя версия проекта, которая активно развивается и может содержать ошибки. Интерфейс поддерживает русский и английский языки, AI-пересказы пока формируются на русском. Результаты AI-анализа требуют проверки пользователем.

## Лицензия

Исходный код TG Radar распространяется по [лицензии MIT](LICENSE).
