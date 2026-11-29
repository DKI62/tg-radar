import { test, expect, type Page } from "@playwright/test";
const reader = (p: Page) => p.getByRole("region", { name: "Панель чтения" });
const nav = (p: Page, name: string) =>
  p.getByRole("navigation").getByRole("button", { name, exact: true });
async function chooseOption(page: Page, label: string, value: string) {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.locator(`[role="option"][data-value="${value}"]`).click();
}
test.beforeEach(async ({ page }) => {
  await page.goto("/");
});
test("loads, navigates every screen and supports global commands", async ({
  page,
}) => {
  await expect(
    page.getByRole("heading", { name: "Обзор", exact: true }),
  ).toBeVisible();
  for (const name of [
    "Обзор",
    "На проверку",
    "Коллекции",
    "Дайджест",
    "Источники",
    "AI Control Center",
    "Настройки",
  ]) {
    await nav(page, name).click();
    await expect(nav(page, name)).toHaveAttribute("aria-current", "page");
  }
  await expect(nav(page, "Находки")).toHaveCount(0);
  await page.keyboard.press("Control+k");
  await page.getByRole("dialog").getByRole("textbox").fill("Настройки");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Настройки" })
    .click();
  await expect(page.getByRole("heading", { name: "Настройки" })).toBeVisible();
});
test("selection, search, filters and arrow navigation", async ({ page }) => {
  await page.getByLabel("Поиск находок").fill("SmallLM");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await page.locator("#select-demo-003").click();
  await expect(
    reader(page).getByRole("heading", { name: /SmallLM/ }),
  ).toBeVisible();
  await page.getByLabel("Очистить поиск").click();
  await page.getByLabel("Показать фильтры").click();
  await chooseOption(page, "Категория", "Python");
  await expect(page.getByRole("listitem")).toHaveCount(2);
  await chooseOption(page, "Источник", "GitHub");
  await expect(page.getByText("Материалы не найдены")).toBeVisible();
  await page.getByRole("button", { name: "Сбросить фильтры" }).click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
test('overview wraps long titles and sources, keeps keyboard focus and opens the reader', async ({ page }) => {
  await nav(page, 'Обзор').click();
  const story = page.locator('.discovery-select').first();
  await expect(story).toBeVisible();
  await story.locator('h3').evaluate(el => { el.textContent = 'Длинный заголовок публикации о техническом обновлении '.repeat(5); });
  await story.locator('.row-metadata > span').last().evaluate(el => { el.textContent = 'Длинное название демонстрационного источника '.repeat(5); });
  for (const width of [1100, 1600]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(await story.locator('.discovery-copy').evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    expect(await story.locator('h3').evaluate(el => el.getBoundingClientRect().height)).toBeGreaterThan(25);
  }
  await story.focus();
  await page.keyboard.press('Tab');
  await page.keyboard.press('Shift+Tab');
  await expect(story).toBeFocused();
  expect(await story.evaluate(el => getComputedStyle(el).outlineStyle)).not.toBe('none');
  await page.keyboard.press('Enter');
  await expect(reader(page)).toBeVisible();
});
test("status, multiple collections and undo preserve notes", async ({
  page,
}) => {
  await reader(page)
    .getByRole("button", { name: "Показать заметки", exact: true })
    .click();
  await reader(page).getByLabel("Мои заметки").fill("Важная заметка");
  for (const collection of ["MCP & Skills", "Codex / Claude / Cursor"]) {
    await reader(page).getByLabel("Назначить коллекции").click();
    await page.getByRole("menuitem", { name: collection, exact: true }).click();
  }
  await expect(
    reader(page).getByRole("button", { name: "MCP & Skills" }),
  ).toBeVisible();
  await reader(page).getByLabel("Статус материала").click();
  await page
    .getByRole("menuitem", { name: "На проверку", exact: true })
    .click();
  await expect(
    reader(page).getByText("На проверку", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("status")
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  await expect(reader(page).getByText("Новое", { exact: true })).toBeVisible();
  await expect(reader(page).getByLabel("Мои заметки")).toHaveValue(
    "Важная заметка",
  );
  await nav(page, "Коллекции").click();
  await page
    .locator(".library-rows")
    .getByRole("button", { name: /^MCP & Skills/ })
    .click();
  await expect(
    page.getByRole("listitem").filter({ hasText: "OpenAI Agents SDK" }),
  ).toHaveCount(1);
});
test("rejected and deferred items can be restored", async ({ page }) => {
  await reader(page).getByLabel("Статус материала").click();
  await page.getByRole("menuitem", { name: "Отклонить", exact: true }).click();
  await expect(page.getByRole("listitem")).toHaveCount(11);
  await page.getByLabel("Показать фильтры").click();
  await chooseOption(page, "Статус", "rejected");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await reader(page).getByLabel("Статус материала").click();
  await page
    .getByRole("menuitem", { name: "Восстановить", exact: true })
    .click();
  await chooseOption(page, "Статус", "all");
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
test("reader tabs, focus, font size and notes survive return", async ({
  page,
}) => {
  await reader(page)
    .getByRole("button", { name: "Показать заметки", exact: true })
    .click();
  await reader(page).getByLabel("Мои заметки").fill("Сохранить в фокусе");
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await reader(page).getByLabel("Фокусное чтение", { exact: true }).click();
  await expect(page.locator(".focus-reader")).toBeVisible();
  await expect(
    page.getByRole("tab", { name: "Читать", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await page
    .getByRole("button", { name: "Настройки чтения", exact: true })
    .click();
  await page.getByRole("menuitem", { name: "L · 19 px", exact: true }).click();
  await expect(reader(page)).toHaveCSS("--reading-size", "19px");
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  await expect(page.getByText(/Демонстрационный анализ/)).toBeVisible();
  await page.getByRole("tab", { name: "Источники", exact: true }).click();
  await expect(
    page.getByText("https://github.com/openai/openai-agents-python", {
      exact: true,
    }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".discovery-pane")).toBeVisible();
  await expect(reader(page).getByLabel("Мои заметки")).toHaveValue(
    "Сохранить в фокусе",
  );
});
test("digest copy does not delete, exports use state, cancel preserves records", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await reader(page)
    .getByRole("button", { name: "Убрать из дайджеста" })
    .click();
  await nav(page, "Дайджест").click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 1");
  await expect(page.getByTestId("digest-preview")).not.toContainText(
    "OpenAI Agents SDK",
  );
  const exportHelp = page.getByLabel("О форматах экспорта", { exact: true });
  await exportHelp.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/с помощью любого ИИ-ассистента/)).toBeVisible();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Копировать для разбора" }).click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 1");
  const title=(await page.locator('.page-intro strong').textContent())?.trim();
  expect(title).toMatch(/^(Утренний|Дневной|Вечерний|Ночной) обзор$/);
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(`# TG Radar — ${title}`);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "JSON", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("demo-batch-001.json");
  await page
    .getByRole("button", { name: "Завершить обзор", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Защищено");
  await page.getByRole("button", { name: "Отмена", exact: true }).click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 1");
  await nav(page, "Обзор").click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
test("finishing a digest retains protected records and processed identities", async ({
  page,
}) => {
  await nav(page, "Дайджест").click();
  await page
    .getByRole("button", { name: "Завершить обзор", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Завершить и очистить демо", exact: true })
    .click();
  await expect(page.getByText("Подборка начинается с находки")).toBeVisible();
  await expect(page.getByText("Обработано ранее: 2.")).toBeVisible();
  await nav(page, "Обзор").click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
test("scan starts, cancels, then deterministically completes", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  await expect(page.getByRole("dialog")).toContainText(
    "Демонстрационный режим",
  );
  await page.getByRole("button", { name: "Отменить проверку" }).click();
  await expect(page.getByTestId("optical-scanner")).toHaveAttribute(
    "data-status",
    "cancelled",
  );
  await page
    .getByRole("button", { name: "Закрыть проверку", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("listitem")).toHaveCount(12);
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  await page.getByRole("button", { name: "К результатам" }).click();
  await expect(page.getByText("Демо завершено · 12 материалов")).toBeVisible();
});
test("preferences persist locally and bridge failure is handled", async ({
  page,
}) => {
  await page.evaluate(() => {
    window.pywebview = {
      api: {
        get_app_info: async () => {
          throw Error("unavailable");
        },
        get_runtime_status: async () => {
          throw Error("unavailable");
        },
      },
    };
  });
  await nav(page, "Настройки").click();
  await page.getByRole("tab", {name:"Помощь",exact:true}).click();
  await expect(page.getByTestId("runtime-status")).toContainText(
    "Мост недоступен",
  );
  await page.getByRole("tab", {name:"Основные",exact:true}).click();
  await page.getByRole("switch", { name: "Уменьшить движение" }).check();
  await expect(page.locator(".app")).toHaveClass(/reduced-motion/);
  await chooseOption(page, "Плотность списка", "compact");
  await page.reload();
  await expect(page.locator(".discovery-scroll")).toHaveClass(/compact/);
  await nav(page, "Настройки").click();
  await page.getByRole("tab", {name:"Помощь",exact:true}).click();
  await expect(page.getByTestId("runtime-status")).toContainText(
    "Browser mock",
  );
});
test("manual review and future connectors stay explicit", async ({ page }) => {
  await nav(page, "На проверку").click();
  await expect(page.getByRole("listitem")).toHaveCount(6);
  await chooseOption(page, "Причина проверки", "Possible duplicate");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await nav(page, "Источники").click();
  await expect(
    page.getByRole("button", { name: /Добавить источник/ }),
  ).toBeEnabled();
  await expect(page.getByText("Подключение аккаунта доступно в Windows desktop-приложении.")).toBeVisible();
  for (const button of await page
    .getByRole("button", { name: "Проверить вручную", exact: true })
    .all())
    await expect(button).toBeDisabled();
  await nav(page, "AI Control Center").click();
  await chooseOption(page, "Основной провайдер", "ollama");
  await expect(page.getByText("Провайдеры не подключены")).toBeVisible();
});
for (const [width, height] of [
  [1920, 1080],
  [1600, 900],
  [1366, 768],
  [1100, 720],
  [900, 700],
])
  test(`responsive workspace ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await expect(
      page.getByRole("heading", { name: "Обзор", exact: true }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    if (width <= 1100) {
      await page
        .getByRole("listitem")
        .first()
        .getByRole("button", { pressed: true })
        .click();
      await expect(reader(page)).toBeVisible();
      await page.getByRole("button", { name: "К списку", exact: true }).click();
      await expect(page.locator(".discovery-pane")).toBeVisible();
    }
    await page.screenshot({
      path: `../docs/qa/ui1-1/browser-discoveries-${width}.png`,
    });
  });
test("mock workflows run with all external requests blocked", async ({
  page,
}) => {
  const external: string[] = [];
  await page.route("**/*", (route) => {
    if (!route.request().url().startsWith("http://127.0.0.1:5173")) {
      external.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  await page.reload();
  await nav(page, "Дайджест").click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 2");
  await nav(page, "AI Control Center").click();
  await chooseOption(page, "Основной провайдер", "openrouter");
  await nav(page, "Обзор").click();
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  await page.getByRole("button", { name: "К результатам" }).click();
  expect(external).toEqual([]);
});
test("capture required QA screens", async ({ page }) => {
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await reader(page).getByLabel("Фокусное чтение", { exact: true }).click();
  await page.screenshot({ path: "../docs/qa/ui1-1/browser-focus-reading.png" });
  await page.keyboard.press("Escape");
  await nav(page, "На проверку").click();
  await page.screenshot({ path: "../docs/qa/ui1-1/browser-manual-review.png" });
  await nav(page, "Дайджест").click();
  await page.screenshot({ path: "../docs/qa/ui1-1/browser-digest.png" });
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.screenshot({ path: "../docs/qa/ui1-1/browser-scan-activity.png" });
});
test("keyboard selection, resizing and reading scroll context", async ({
  page,
}) => {
  await page.locator("#select-demo-001").focus();
  await page.keyboard.press("ArrowDown");
  await expect(
    reader(page).getByRole("heading", {
      name: "Cursor: редактор с агентным режимом",
    }),
  ).toBeVisible();
  const separator = page.getByRole("separator", {
    name: "Изменить ширину панелей",
  });
  await separator.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(separator).toHaveAttribute("aria-valuenow", "53");
  await page.locator("#select-demo-001").click();
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await page.locator(".reader-scroll").evaluate((el) => {
    el.scrollTop = 220;
  });
  await page.locator(".discovery-scroll").evaluate((el) => {
    el.scrollTop = 170;
  });
  const listScroll=await page.locator(".discovery-scroll").evaluate(el=>el.scrollTop);
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await reader(page).getByLabel("Фокусное чтение", { exact: true }).click();
  expect(
    await page.locator(".reader-scroll").evaluate((el) => el.scrollTop),
  ).toBeGreaterThan(100);
  await page.keyboard.press("Escape");
  expect(
    await page.locator(".discovery-scroll").evaluate((el) => el.scrollTop),
  ).toBeCloseTo(listScroll,0);
  expect(
    await page.locator(".reader-scroll").evaluate((el) => el.scrollTop),
  ).toBeGreaterThan(100);
});
test("confirmed cleanup archives only unprotected items and scan does not resurrect them", async ({
  page,
}) => {
  await page.locator("#select-demo-002").click();
  await reader(page)
    .getByRole("button", { name: "Добавить в дайджест" })
    .click();
  await nav(page, "Дайджест").click();
  await page
    .getByRole("button", { name: "Завершить обзор", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText(
    "Можно убрать из активного списка: 1",
  );
  await page
    .getByRole("button", { name: "Завершить и очистить демо", exact: true })
    .click();
  await nav(page, "Обзор").click();
  await expect(page.getByRole("listitem")).toHaveCount(11);
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  await page.getByRole("button", { name: "К результатам" }).click();
  await expect(page.getByRole("listitem")).toHaveCount(11);
});
test("empty collection, reset confirmation and article links stay controlled", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await page.getByRole("link", { name: /Документация OpenAI/ }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "https://openai.github.io/openai-agents-python/",
  );
  expect(context.pages()).toHaveLength(1);
  await nav(page, "Коллекции").click();
  await page
    .locator(".library-rows")
    .getByRole("button", { name: /^Общее AI/ })
    .click();
  await expect(page.getByText("Коллекция пуста")).toBeVisible();
  await nav(page, "Настройки").click();
  await page.getByRole("tab", {name:"Хранилище",exact:true}).click();
  await page.getByRole("button", { name: "Сбросить демо-данные" }).click();
  await page.getByRole("button", { name: "Отмена", exact: true }).click();
  await page.getByRole("button", { name: "Сбросить демо-данные" }).click();
  await page.getByRole("button", { name: "Сбросить", exact: true }).click();
  await nav(page, "Обзор").click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
