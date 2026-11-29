import { expect, test, type Page } from "@playwright/test";

const nav = (page: Page, name: string) => page.getByRole("navigation", { name: "Главная навигация" })
  .getByRole("button", { name, exact: true });
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const methods = ["get_app_info", "get_runtime_status", "get_data_snapshot", "get_discovery",
  "get_discoveries_page", "apply_data_action", "get_pipeline_state", "get_ai_state", "get_ai_result", "get_telegram_state", "telegram_action"];

async function call(method: string, args: unknown[] = []) {
  const response = await fetch("http://127.0.0.1:8766/", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ method, args }),
  });
  return response.json();
}

test.beforeAll(async () => {
  expect((await call("product_profile", [true])).ok).toBe(true);
  expect((await call("configure_pipeline", [{showDemo:true}])).ok).toBe(true);
});
test.afterAll(async () => { await call("product_profile", [false]); });

async function openNative(page: Page) {
  await page.addInitScript(names => {
    Object.defineProperty(navigator, "userAgent", { value: navigator.userAgent + " TG-Radar-Native/1.0" });
    window.pywebview = { api: Object.fromEntries(names.map(method => [method, async (...args: unknown[]) => {
      const response = await fetch("http://127.0.0.1:8766/", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ method, args }),
      });
      return response.json();
    }])) } as unknown as typeof window.pywebview;
  }, methods);
  await page.goto("/");
}

test("library keeps publications and other memberships across rename, removal and restart", async ({ page }) => {
  test.setTimeout(150000);
  await openNative(page);
  const name = "Библиотека приемки";
  const renamed = "Сохранённые руководства";
  await nav(page, "Коллекции").click();
  await page.getByRole("button", { name: "Создать коллекцию", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill(name);
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("button", { name: name + " 0 публ.", exact: true })).toBeVisible();
  await nav(page, "Обзор").click();
  await page.locator("#select-demo-001").click();
  const title = await page.locator("#select-demo-001 h3").textContent();
  const reader = page.getByRole("region", { name: "Панель чтения" });
  await reader.getByRole("button", { name: "Назначить коллекции" }).click();
  await page.getByRole("menuitem", { name, exact: true }).click();
  await expect(reader.getByRole("button", { name, exact: true })).toBeVisible();
  await nav(page, "Коллекции").click();
  await page.getByRole("button", { name: "Действия коллекции " + name }).click();
  await page.getByRole("menuitem", { name: "Переименовать" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill(renamed);
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("button", { name: renamed + " 1 публ.", exact: true })).toBeVisible();
  await call("reopen");
  await page.reload();
  await nav(page, "Коллекции").click();
  await page.getByRole("button", { name: renamed + " 1 публ.", exact: true }).click();
  await expect(page.getByRole("list", { name: "Публикации коллекции" }).getByRole("listitem")).toHaveCount(1);
  await expect(page.locator(".filter-tabs")).toHaveCount(0);
  await page.locator("#select-demo-001").click();
  await expect(reader.getByRole("heading", { name: title!, exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Действия: " + title, exact: true }).click();
  await page.getByRole("menuitem", { name: "Убрать из коллекции" }).click();
  await expect(page.getByText("Коллекция пуста", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "К списку коллекций" }).click();
  await page.getByRole("button", { name: "Действия коллекции " + renamed }).click();
  await page.getByRole("menuitem", { name: "Удалить коллекцию" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Удалить коллекцию" }).click();
  await expect(page.getByRole("button", { name: "Действия коллекции " + renamed })).toHaveCount(0);
  await nav(page, "Обзор").click();
  await expect(page.locator("#select-demo-001")).toBeVisible();
});

for (const [width, height] of [[1600, 900], [1280, 720], [1024, 768], [800, 600]]) {
  test("reader, library, sources and settings at " + width + "×" + height, async ({ page }, info) => {
    test.setTimeout(120000);
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ reducedMotion: "reduce" });
    if (width === 800) {
      await page.route("http://127.0.0.1:8766/", async route => {
        if (route.request().method() !== "POST" || route.request().postDataJSON()?.method !== "get_data_snapshot") {
          await route.continue();
          return;
        }
        const response = await route.fetch();
        const payload = await response.json();
        payload.data.collections.push(...Array.from({ length: 24 }, (_, index) => ({
          id: "visual-collection-" + index,
          name: "Проверка длинного названия коллекции по руководствам и обновлениям " + (index + 1),
          realCount: 0,
          demoCount: 0,
        })));
        await route.fulfill({ response, json: payload });
      });
    }
    await openNative(page);
    async function capture(name: string) {
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      expect(await page.locator(".app-main").evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
      await page.screenshot({ path: info.outputPath(name + ".png") });
    }
    await expect(nav(page, "Находки")).toHaveCount(0);
    await expect(nav(page, "На проверку")).toHaveCount(1);
    await expect(page.locator("#select-demo-001")).toBeVisible();
    await capture("overview");
    await page.locator("#select-demo-001").click();
    await tab(page, "Анализ").click();
    await expect(page.getByText("Потенциальная ценность", { exact: true })).toHaveCount(0);
    await capture("reader");
    await nav(page, "На проверку").click();
    await capture("review");
    await nav(page, "Коллекции").click();
    await expect(page.getByRole("button", { name: "Создать коллекцию" })).toBeInViewport();
    await capture("collections");
    if (width === 800) {
      const last = page.locator(".library-open").filter({ hasText: /обновлениям 24/ });
      await last.scrollIntoViewIfNeeded();
      await expect(last).toBeInViewport();
      await last.focus();
      await expect(last).toBeFocused();
      await capture("collections-scrolled");
    }
    await nav(page, "Дайджест").click();
    await capture("digest");
    await nav(page, "Источники").click();
    await expect(page.getByRole("region", { name: "Подключение Telegram" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Собрать новости", exact: true })).toBeInViewport();
    await capture("sources");
    await nav(page, "Настройки").click();
    await expect(page.getByRole("region", { name: "Подключение Telegram" })).toHaveCount(0);
    await tab(page, "Основные").focus();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "Интересы")).toBeFocused();
    await expect(tab(page, "Интересы")).toHaveAttribute("aria-selected", "true");
    await page.getByRole("tablist", { name: "Раздел настроек" }).getByRole("tab", { name: "Хранилище" }).click();
    await expect(page.getByText("data/", { exact: true })).toBeVisible();
    await capture("storage");
    await tab(page, "Помощь").click();
    await expect(page.getByTestId("runtime-status")).toBeVisible();
    await tab(page, "Основные").click();
    await capture("settings");
  });
}
