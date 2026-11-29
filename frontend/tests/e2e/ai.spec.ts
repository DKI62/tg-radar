import { test, expect as baseExpect, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
const qa = "../docs/qa/ai1/";
mkdirSync(qa, { recursive: true });
test.setTimeout(240000);
const expect = baseExpect.configure({ timeout: 45000 });
const methods = ["get_app_info", "get_runtime_status", "get_data_snapshot", "apply_data_action", "get_discoveries_page", "start_source_scan", "get_source_scan", "cancel_source_scan", "get_ai_state", "configure_ai", "discover_ai_models", "get_ai_result", "preview_ai_batch", "start_ai_analysis", "cancel_ai_analysis", "get_pipeline_state", "configure_pipeline", "pipeline_command"];
async function fixture(method: string, args: unknown[] = []) {
  const response = await fetch("http://127.0.0.1:8766/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ method, args }) });
  return response.json();
}
test.beforeAll(async () => { await fixture("ai_profile", [true]); });
test.afterAll(async () => { await fixture("ai_profile", [false]); });
async function native(page: Page) {
  await page.addInitScript((names) => {
    Object.defineProperty(navigator, "userAgent", { value: navigator.userAgent + " TG-Radar-Native/1.0" });
    Object.assign(window, { pywebview: { api: Object.fromEntries(names.map((method) => [method, async (...args: unknown[]) => {
      const response = await fetch("http://127.0.0.1:8766/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ method, args }) }); return response.json();
    }])) } });
  }, methods);
  await page.goto("/");
}
async function nav(page: Page, name: string) { await page.getByRole("navigation").getByRole("button", { name, exact: true }).click(); }
async function select(page: Page, name: string, value: string) {
  await page.getByRole("combobox", { name, exact: true }).click();
  await page.locator(`[role="option"][data-value="${value}"]`).click();
}
async function setup(page: Page) {
  await nav(page, "AI Control Center");
  await select(page, "Режим анализа", "ollama");
  await page.getByRole("tab", {name:"Провайдеры", exact:true}).click();
  await page.getByRole("button", {name:"Настроить Ollama", exact:true}).click();
  await page.getByText("Проверить Ollama и модели", { exact: true }).click();
  await expect(page.getByText(/127.0.0.1:11434 · Доступен/)).toBeVisible();
  await page.getByRole("tab", {name:"Обзор", exact:true}).click();
  await select(page, "Локальная модель", "fixture:4b");
}
async function collectFixtureArticle(page: Page) {
  await nav(page, "Источники"); await page.getByText("Добавить источник", { exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название", { exact: true }).fill("AI public fixture");
  await dialog.getByLabel("Адрес RSS / Atom").fill("https://example.org/ai-feed");
  await dialog.getByText("Сохранить источник", { exact: true }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("region", { name: "AI public fixture", exact: true }).getByRole("button", { name: "Проверить источник", exact: true }).click();
  await page.getByRole("button", { name: "К находкам", exact: true }).click();
}
test("AI selects a model, analyzes a public fixture, persists across restart, caches and explicitly reanalyzes", async ({ page }) => {
  await fixture("ai_fixture", ["success"]); await native(page); await setup(page);
  await collectFixtureArticle(page);
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  const count = (await fixture("ai_fixture", ["success"])).calls;
  await page.getByRole("button", { name: "Анализировать материал", exact: true }).click();
  await expect(page.getByRole("region", { name: "AI-анализ", exact: true }).getByRole("heading",{name:"Анализируется",exact:true})).toBeVisible();
  await expect(page.getByTestId("ai-result")).toContainText("Полезность");
  expect((await fixture("ai_fixture", ["success"])).calls).toBe(count + 1);
  await page.screenshot({ path: qa + "structured-public-analysis.png" });
  await fixture("reopen"); await page.reload();
  await nav(page, "Обзор");
  await page.getByRole("listitem").filter({ hasText: "Offline Python release" }).first().click();
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  await expect(page.getByTestId("ai-result")).toContainText("Полезность");
  await expect(page.getByRole("button", { name: "Проанализировать заново", exact: true })).toBeEnabled();
  expect((await fixture("ai_fixture", ["success"])).calls).toBe(count + 1);
  await page.getByRole("button", { name: "Проанализировать заново", exact: true }).click();
  await expect(page.getByRole("button", { name: "Проанализировать заново", exact: true })).toBeEnabled();
  await expect.poll(async() => (await fixture("ai_fixture", ["success"])).calls).toBe(count + 2);
  await expect.poll(async() => (await fixture("get_ai_state")).data.job?.status).toBe("completed");
});
test("AI shows invalid output, keeps previous success and records an explicit cloud-to-local fallback", async ({ page }) => {
  await fixture("ai_fixture", ["success"]); await native(page); await setup(page);
  await nav(page, "Обзор");
  if (!await page.getByRole("region", {name:"Панель чтения"}).getByRole("heading", {name:"Offline Python release",exact:true}).isVisible()) {
    await collectFixtureArticle(page);
  }
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  const snapshot = (await fixture("get_data_snapshot")).data;
  const article = snapshot.items.find((item: { title: string }) => item.title === "Offline Python release");
  expect(article).toBeDefined();
  const previous = await fixture("get_ai_result", [article.id]);
  if (!previous.data.latest) await page.getByRole("button", { name: "Анализировать материал", exact: true }).click();
  await expect(page.getByTestId("ai-result")).toBeVisible();
  await fixture("ai_fixture", ["invalid"]);
  await page.getByRole("button", { name: "Проанализировать заново", exact: true }).click();
  await expect(page.getByRole("alert").filter({hasText:"Публикация сохранена"})).toBeVisible();
  await expect(page.getByRole("region",{name:"AI-анализ",exact:true}).getByRole("heading",{name:"Предыдущий анализ",exact:true})).toBeVisible();
  await expect(page.getByTestId("ai-result")).toBeVisible();
  await nav(page, "AI Control Center");
  await select(page, "Режим анализа", "auto");
  await page.getByRole("tab", {name:"Автоматизация", exact:true}).click();
  await page.getByText("Дополнительные параметры автоматизации",{exact:true}).click();
  await page.getByRole("switch", { name: "Разрешить fallback на Ollama", exact: true }).click();
  await expect(page.getByRole("switch", { name: "Разрешить fallback на Ollama", exact: true })).toBeChecked();
  await page.getByRole("tab", {name:"Провайдеры", exact:true}).click();
  const openrouter = page.locator(".ai-cloud-provider").filter({has:page.getByRole("heading",{name:"OpenRouter",exact:true})});
  await openrouter.getByRole("button",{name:"Настроить",exact:true}).click();
  await openrouter.getByRole("switch",{name:"Включить OpenRouter"}).click();
  await expect(openrouter.getByRole("switch",{name:"Включить OpenRouter"})).toBeChecked();
  await page.getByText("Разрешения и лимиты",{exact:true}).click();
  await page.getByText("Разрешить передачу публичных фрагментов", { exact: true }).click();
  await page.getByRole("button", { name: "Подтверждаю передачу", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect.poll(async () => (await fixture("get_pipeline_state")).data.settings.profilesCloudConsent).toBe(true);
  await fixture("ai_fixture", ["fallback"]);
  await nav(page, "Обзор"); await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  await page.getByRole("button", { name: "Повторить анализ", exact: true }).click();
  await expect.poll(async()=>{const s=(await fixture("get_ai_state")).data;return [s.job?.status,s.job?.results?.[0]?.fallback,s.job?.results?.[0]?.error];},{timeout:45000}).toEqual(["completed",true,null]);
  await page.screenshot({ path: qa + "explicit-fallback.png" });
});

test("AI Engine stays compact and shows one cloud configuration at a time", async ({page}) => {
  await page.setViewportSize({width:900,height:700});
  await native(page);
  await nav(page,"AI Control Center");
  const tab = async (name:string) => page.getByRole("tab",{name,exact:true}).click();
  await tab("Автоматизация");
  await expect(page.getByText("Диагностика",{exact:true})).toBeVisible();
  await tab("Провайдеры");
  const open = (name:string) => page.locator(".ai-cloud-provider")
    .filter({has:page.getByRole("heading",{name,exact:true})}).getByRole("button",{name:"Настроить",exact:true}).click();
  await open("Groq");
  await expect(page.getByLabel("API-ключ Groq")).toHaveAttribute("type","password");
  await open("Google Gemini");
  await expect(page.getByLabel("API-ключ Groq")).toHaveCount(0);
  await expect(page.getByLabel("API-ключ Google Gemini")).toBeVisible();
  await expect.poll(() => page.locator(".ai-engine").evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await page.screenshot({path:qa + "ai-engine-compact.png"});
  await tab("Провайдеры");await page.getByRole("button",{name:"Настроить Ollama",exact:true}).click();
  await expect(page.getByRole("button",{name:"Проверить Ollama и модели"})).toBeVisible();
  await tab("Автоматизация");
  await expect(page.getByText("Диагностика",{exact:true})).toBeVisible();
});

test("Manual OmniRoute combo is saved and used by Reader and the shared queue", async ({ page }) => {
  await fixture("omni_profile", [true]);
  try {
    expect((await fixture("omniroute_queue")).ok).toBe(true);
    const before = (await fixture("ai_fixture", ["success"])).calls;
    const completion = {provider: "omniroute", path: "/v1/chat/completions", model: "fixture-analysis-combo"};
    await native(page);
    await nav(page, "AI Control Center");
    await select(page, "Режим анализа", "manual");
    await select(page, "Провайдер", "omniroute");
    await page.getByRole("button", {name: "Проверить маршрут"}).click();
    await select(page, "Модель или комбо", "fixture-analysis-combo");
    await expect(page.getByText("Модель найдена в каталоге провайдера.", {exact:true})).toBeVisible();
    await expect(page.getByText(/Стоимость вызова этого маршрута не подтверждена/)).toBeVisible();
    await page.getByRole("button", {name: "Настроить разрешения"}).click();
    const provider = page.locator(".ai-cloud-provider").filter({has:page.getByRole("heading",{name:"OmniRoute",exact:true})});
    for (const control of [
      provider.getByRole("switch", {name:"Включить OmniRoute"}),
      page.getByRole("group", {name:"Разрешить передачу выбранным провайдерам"}).getByLabel("OmniRoute", {exact:true}),
      page.getByLabel("Разрешить ручные запросы с неподтверждённой стоимостью"),
    ]) {
      await control.click();
      await expect(control).toBeChecked();
    }
    await page.getByText("Разрешить передачу публичных фрагментов", {exact:true}).click();
    const dialog = page.getByRole("dialog", {name: "Разрешить облачную обработку?"});
    await dialog.getByRole("button", {name: "Подтверждаю передачу"}).click();
    await expect(dialog).toBeHidden();
    expect((await fixture("ai_fixture", ["success"])).calls).toBe(before);

    await fixture("reopen");
    await page.reload();
    await nav(page, "AI Control Center");
    await expect(page.getByRole("combobox", {name: "Провайдер", exact: true})).toContainText("OmniRoute");
    await expect(page.getByRole("combobox", {name: "Модель или комбо"})).toContainText("fixture-analysis-combo");
    await expect(page.getByRole("button", {name: "Настроить разрешения"})).toHaveCount(0);
    await nav(page, "Обзор");
    await page.getByRole("listitem").filter({hasText: "Python extension MCP release"}).click();
    await page.getByRole("tab", {name: "Анализ", exact: true}).click();
    await page.getByRole("button", {name: "Анализировать материал", exact: true}).click();
    await expect(page.getByTestId("ai-result")).toBeVisible();
    const direct = (await fixture("get_ai_result", ["omniroute-direct"])).data.latest;
    expect(direct).toMatchObject({provider: "omniroute", model: "fixture-analysis-combo", actual_model: "openai/gpt-oss-120b"});
    await page.getByText("Технические детали анализа", {exact:true}).click();
    await expect(page.getByText(/fixture-analysis-combo · Краткий v5/)).toBeVisible();
    await expect(page.getByText(/Лимит ответа 2304.*reasoning 200/)).toBeVisible();
    await expect(page.getByText("Завершение · stop",{exact:true})).toBeVisible();
    await expect(page.getByText("Ответ получен · JSON: Корректен · Схема: Корректен",{exact:true})).toBeVisible();
    await expect(page.getByText(/Подтверждены в источнике/).first()).toBeVisible();
    let jobs = (await fixture("get_pipeline_state")).data.jobs;
    expect(jobs.filter((job: { discovery_id: string }) => job.discovery_id === "omniroute-direct")).toHaveLength(1);
    expect(jobs.find((job: { discovery_id: string }) => job.discovery_id === "omniroute-queued").status).toBe("queued");
    expect(jobs.find((job: { discovery_id: string }) => job.discovery_id === "omniroute-waiting").status).toBe("waiting_for_route");
    expect((await fixture("ai_fixture", ["success"])).completions.slice(before)).toEqual([completion]);

    await nav(page, "AI Control Center");
    await page.getByRole("tab",{name:"Обработка",exact:true}).click();
    await page.getByRole("button", {name: "Запустить AI-анализ"}).click();
    await page.getByRole("dialog").getByRole("button", {name:"Запустить",exact:true}).click();
    await expect.poll(async () => (await fixture("get_ai_result", ["omniroute-queued"])).data?.latest?.actual_model)
      .toBe("openai/gpt-oss-120b");
    jobs = (await fixture("get_pipeline_state")).data.jobs;
    expect(jobs.find((job: { discovery_id: string }) => job.discovery_id === "omniroute-waiting").status).toBe("waiting_for_route");
    expect((await fixture("ai_fixture", ["success"])).completions.slice(before)).toEqual([completion, completion]);

    await fixture("ai_fixture", ["schema"]);
    await nav(page, "Обзор");
    await page.getByRole("listitem").filter({hasText: "Python extension MCP release"}).click();
    await page.getByRole("tab", {name: "Анализ", exact: true}).click();
    await page.getByRole("button", {name: "Проанализировать заново", exact: true}).click();
    await expect(page.getByRole("alert").filter({hasText:"Публикация сохранена"})).toBeVisible();
    const failed = (await fixture("get_ai_state")).data.job;
    expect(failed.status).toBe("failed");
    expect(failed.results[0].code).toBe("AI_OUTPUT_SCHEMA");
    expect(failed.error).toContain("схеме анализа");
    await page.getByText("Технические детали анализа", {exact:true}).click();
    await expect(page.getByText("$.scores.relevance", {exact:true})).toBeVisible();
    await expect(page.getByText(/JSON: Корректен · Схема: Ошибка/)).toBeVisible();
    await page.getByRole("button", {name:"К обработке",exact:true}).click();
    await page.getByText("Управление заданиями",{exact:true}).click();
    const failedRow=page.getByRole("row").filter({hasText:"Python extension MCP release"});
    await failedRow.getByText("Попытки",{exact:true}).click();
    await expect(failedRow.getByText("$.scores.relevance",{exact:true})).toBeVisible();
    expect((await fixture("get_ai_result", ["omniroute-direct"])).data.latest).toEqual(direct);
    expect((await fixture("ai_fixture", ["success"])).completions.slice(before)).toEqual([completion, completion, completion]);
  } finally {
    await fixture("ai_fixture", ["success"]);
    await fixture("ai_profile", [true]);
  }
});

for (const [width, height] of [[1600, 900], [1280, 720], [1024, 768], [800, 600]]) {
  test("AI Engine layout " + width + "×" + height, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height });
    const longId = "fixture/" + "model".repeat(32) + ":free";
    const longName = "ПроверочнаяМодель".repeat(12);
    const message = "Нет ответа от провайдера. " + "длинная-диагностическая-строка".repeat(10);
    const checkedAt = Math.floor(Date.now() / 1000);
    const model = {id: longId, name: longName, provider: "openrouter", freeAccess: "zero_price", price: null,
      checkedAt, fresh: true, available: true, grade: "A", policy: {pinned: true}};
    let filled = false;
    const seedState=(await fixture("get_ai_state")).data;
    await page.route("http://127.0.0.1:8766/", async route => {
      if (route.request().method() !== "POST") return route.continue();
      const body = route.request().postDataJSON();
      if (!["get_ai_state", "configure_ai", "discover_ai_models"].includes(body.method)) return route.continue();
      if (body.args?.[0]?.action === "check_provider") {
        return route.fulfill({headers: {"Access-Control-Allow-Origin":"http://127.0.0.1:5173"}, json: {ok: false, error: {code: "AI_UNAVAILABLE", message}}});
      }
      const data = {
        ...seedState,
        job: null,
        settings: {...seedState.settings, mode: "manual", manualProvider: "openrouter", openrouterModel: longId, ollamaModel: longId},
        models: {...seedState.models, openrouter: [model], ollama: [model]},
        credentials: {...seedState.credentials, openrouter: "stored"},
        catalog: {
          models: filled ? [model, {...model, id: "fixture/reserve:free", name: "Reserve", grade: "B", policy: {}},
            {...model, id: "fixture/weak:free", name: "Weak", grade: "C", policy: {excluded: true}}] : [],
          sources: {}, quotas: {openrouter: {remaining: 3, observedAt: checkedAt}},
        },
      };
      await route.fulfill({headers: {"Access-Control-Allow-Origin":"http://127.0.0.1:5173"}, json: {ok:true,data}});
    });
    await native(page);
    await nav(page, "AI Control Center");
    const engine = page.getByRole("region", {name: "AI Engine"});
    const tab = (name: string) => engine.getByRole("tab", {name, exact: true});
    const panel = engine.locator(".ai-engine-panel");
    const checkGeometry = async () => {
      const issues = await panel.evaluate(root => {
        const bounds = root.getBoundingClientRect();
        const controls = Array.from(root.querySelectorAll<HTMLElement>("button, input:not([type=hidden]), summary"))
          .filter(element => {
            for (let details = element.closest("details"); details; details = details.parentElement?.closest("details") ?? null) {
              if (!details.open && !details.querySelector(":scope > summary")?.contains(element)) return false;
            }
            return element.getClientRects().length && element.getBoundingClientRect().width > 1;
          });
        const rects = controls.map(element => ({element, rect: element.getBoundingClientRect()}));
        const problems: string[] = [];
        if (document.documentElement.scrollWidth > window.innerWidth + 1 || root.scrollWidth > root.clientWidth + 1) {
          problems.push("horizontal overflow");
        }
        for (const [index, {element,rect}] of rects.entries()) {
          const text = element.textContent?.trim().slice(0,60) || element.getAttribute("aria-label") || element.tagName;
          if (rect.left < bounds.left - 1 || rect.right > bounds.right + 1) problems.push("outside: " + text);
          for (const other of rects.slice(index+1)) {
            if (element.contains(other.element) || other.element.contains(element)) continue;
            const b = other.rect;
            if (Math.min(rect.right,b.right) - Math.max(rect.left,b.left) > 1 &&
                Math.min(rect.bottom,b.bottom) - Math.max(rect.top,b.top) > 1) problems.push("overlap: " + text);
          }
        }
        return problems;
      });
      expect(issues).toEqual([]);
    };

    await expect(tab("Обзор")).toHaveAttribute("aria-selected", "true");
    await expect(panel.getByRole("combobox", {name: "Режим анализа"})).toBeEnabled();
    await checkGeometry();
    await page.screenshot({path:testInfo.outputPath("overview.png")});
    await tab("Автоматизация").click();
    await checkGeometry();
    await page.screenshot({path:testInfo.outputPath("automation.png")});
    await expect(panel.getByRole("heading",{name:"Политика маршрутизации"})).toBeVisible();
    await panel.getByText("Каталог и приоритеты моделей",{exact:true}).click();
    await expect(panel.getByText("Подходящих моделей нет", {exact: false})).toBeVisible();
    await checkGeometry();

    filled = true;
    await panel.getByRole("button", {name: "Обновить каталог"}).click();
    const row = panel.locator(".ai-model").filter({hasText: longName});
    await row.locator("summary").click();
    await expect(row.getByText(longId, {exact:true})).toBeVisible();
    await expect(panel.getByText("Исключена", {exact:true})).toBeVisible();
    await checkGeometry();
    const save = row.getByRole("button", {name: "Сохранить правила модели"});
    await save.scrollIntoViewIfNeeded();
    await save.click({trial:true});
    await page.screenshot({path:testInfo.outputPath("routes.png")});

    await tab("Провайдеры").click();
    for (const provider of ["Groq", "Google Gemini", "OmniRoute", "OpenRouter"]) {
      const region = panel.locator(".ai-cloud-provider").filter({has:page.getByRole("heading",{name:provider,exact:true})});
      await region.getByRole("button",{name:"Настроить",exact:true}).click();
      await expect(panel.locator(".ai-provider-form")).toHaveCount(1);
      await expect(region.getByLabel("API-ключ "+provider)).toHaveAttribute("type","password");
      await region.getByRole("button",{name:"Проверить "+provider+" и модели"}).click();
      await expect(engine.getByRole("alert")).toContainText(message);
      await checkGeometry();
      await region.getByRole("button",{name:provider==="OpenRouter"?"Удалить ключ":"Сохранить ключ"}).click({trial:true});
    }
    await page.screenshot({path:testInfo.outputPath("providers.png")});
    await panel.getByRole("button",{name:"Добавить совместимый API"}).click();
    await expect(panel.getByText("Base URL",{exact:true})).toBeVisible();
    await expect(panel.getByText("ID модели вручную",{exact:true})).toBeVisible();
    await checkGeometry();
    await page.screenshot({path:testInfo.outputPath("custom-provider.png")});
    await tab("Обзор").click();
    await checkGeometry();
    const cloudSelect = panel.getByRole("combobox", {name: "Модель или комбо"});
    const triggerWidth = (await cloudSelect.boundingBox())?.width;
    expect(triggerWidth).toBeGreaterThan(0);
    await cloudSelect.click();
    await expect(page.getByRole("option").filter({hasText:longName})).toBeVisible();
    const menu = page.getByRole("listbox");
    await expect.poll(() => menu.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    expect((await menu.boundingBox())?.width).toBeLessThanOrEqual(triggerWidth! + 1);
    await page.keyboard.press("Escape");

    await tab("Провайдеры").click();await panel.getByRole("button",{name:"Настроить Ollama",exact:true}).click();
    await panel.getByRole("button",{name:"Проверить Ollama и модели"}).click({trial:true});
    await checkGeometry();
    await tab("Обзор").click();
    await expect(panel.getByRole("combobox",{name:"Режим анализа"})).toContainText("Ручной облачный");
    await checkGeometry();
    await page.locator(".ai-navigation").click();
    await expect(tab("Обработка")).toHaveAttribute("aria-selected","true");
    await expect(tab("Сейчас")).toHaveAttribute("aria-selected","true");
    await checkGeometry();
    await page.screenshot({path:testInfo.outputPath("queue.png")});
    for (const view of ["История"]) {
      await tab(view).click();
      await checkGeometry();
      await page.screenshot({path:testInfo.outputPath("history.png")});
    }
  });
}
