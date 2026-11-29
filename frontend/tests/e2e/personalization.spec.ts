import { expect, test, type Page } from "@playwright/test";

const base = "http://127.0.0.1:8766/";
const methods = ["get_app_info", "get_runtime_status", "get_data_snapshot", "get_discovery",
  "get_discoveries_page", "apply_data_action", "get_pipeline_state", "pipeline_command", "configure_pipeline",
  "get_ai_state", "get_ai_result", "configure_ai", "preview_ai_batch", "start_ai_analysis", "cancel_ai_analysis"];
const primaryTitle = "Обновление регламента обслуживания автомобиля";
const sizes = [[1600, 900], [1280, 720], [1024, 768], [800, 600]] as const;
const firstInterest = "Обслуживание автомобиля";
const description = "Как правильно и безопасно проверять тормозную жидкость автомобиля.";

async function call(method: string, args: unknown[] = []) {
  const response = await fetch(base, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ method, args }) });
  expect(response.ok).toBe(true);
  const value = await response.json();
  expect(value.ok).not.toBe(false);
  return value.data ?? value;
}
async function open(page: Page) {
  await page.addInitScript(({ methods, base }) => {
    Object.defineProperty(navigator, "userAgent", { value: navigator.userAgent + " TG-Radar-Native/1.0" });
    window.pywebview = { api: Object.fromEntries(methods.map(method => [method, async (...args: unknown[]) => {
      const response = await fetch(base, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method, args }) });
      return response.json();
    }])) } as unknown as typeof window.pywebview;
  }, { methods, base });
  await page.goto("/");
}
const nav = (page: Page, name: string) => page.getByRole("navigation", { name: "Главная навигация" })
  .getByRole("button", { name, exact: true });
const next = (page: Page) => page.getByRole("dialog").getByRole("button", { name: "Далее", exact: true });
async function settings(page: Page) {
  await nav(page, "Настройки").click();
  const tabs = page.getByRole("tablist", { name: "Раздел настроек" });
  await tabs.getByRole("tab", { name: "Основные" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tabs.getByRole("tab", { name: "Интересы" })).toBeFocused();
  await expect(page.getByRole("region", { name: "Редактор интересов" })).toBeVisible();
}
async function draft(page: Page, title: string, body: string) {
  await page.getByRole("button", { name: "Новый интерес" }).click();
  await page.getByLabel("Название интереса").fill(title);
  await next(page).click();
  await page.getByLabel("Описание интереса").fill(body);
  await next(page).click();
  await page.getByLabel("Что исключить").fill("Реклама дилеров без полезных сведений");
  await next(page).click();
  await page.getByLabel("Ключевые понятия").fill("тормоза\nавтомобиль");
  await next(page).click();
}
async function save(page: Page) {
  await next(page).click();
  await page.getByRole("button", { name: "Сохранить интерес" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}
test.beforeAll(async () => {
  await call("interest_profile", [true]);
  await call("configure_pipeline", [{ interestProfiles: [] }]);
  await call("configure_ai", [{ ollamaModel: "fixture:4b" }]);
  expect((await call("discover_ai_models", ["ollama"])).routeReady).toBe(true);
});
test.afterAll(async () => { await call("interest_profile", [false]); });

test("interest wizard, local and explicit preview, restart, Reader and digest", async ({ page }, info) => {
  test.setTimeout(100_000);
  await open(page);
  await settings(page);
  await expect(page.getByText("Интересов пока нет")).toBeVisible();
  const initial = (await call("ai_fixture", ["personalization"])).calls;
  await draft(page, firstInterest, description);
  await page.getByRole("button", { name: "Посмотреть примеры" }).click();
  await expect(page.getByText(/Публикаций пока нет/)).toBeVisible();
  expect((await call("ai_fixture", ["personalization"])).calls).toBe(initial);
  await page.getByRole("button", { name: "Отмена", exact: true }).click();
  await expect(page.getByRole("button", { name: "Новый интерес" })).toBeFocused();

  await call("interest_sample", [225]);
  await draft(page, firstInterest, description);
  await page.getByRole("button", { name: "Посмотреть примеры" }).click();
  const sample = page.getByRole("radio", { name: primaryTitle, exact: true });
  await expect(sample).toBeVisible();
  expect((await call("ai_fixture", ["personalization"])).calls).toBe(initial);
  await sample.check();
  await page.getByRole("button", { name: "Проверить через AI" }).click();
  await expect(page.getByText(/Оценка AI/)).toBeVisible({ timeout: 20_000 });
  expect((await call("ai_fixture", ["personalization"])).calls).toBe(initial + 1);
  expect((await call("get_ai_result", ["interests-sample-0000"])).latest).toBeNull();
  await page.screenshot({ path: info.outputPath("wizard-preview.png"), animations: "disabled" });
  await save(page);
  await draft(page, "Сад", "Полив и уход за растениями.");
  await save(page);
  await page.getByRole("button", { name: "Редактировать Сад" }).click();
  await page.getByLabel("Название интереса").fill("Балконный сад");
  for (let i = 0; i < 5; i++) await next(page).click();
  await page.getByRole("button", { name: "Сохранить интерес" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "Управление интересом Балконный сад" }).click();
  await page.getByRole("menuitem", { name: "Отключить", exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Балконный сад" })).toContainText("Отключён");
  await call("reopen");
  await page.reload();
  await settings(page);
  await expect(page.getByRole("listitem").filter({ hasText: "Балконный сад" })).toContainText("Отключён");
  expect((await call("ai_fixture", ["personalization"])).calls).toBe(initial + 1);

  await call("start_ai_analysis", [{ ids: ["interests-sample-0000"], force: false }]);
  await expect.poll(async () => (await call("get_ai_state")).job?.status, { timeout: 20_000 }).toBe("completed");
  expect((await call("ai_fixture", ["personalization"])).calls).toBe(initial + 2);
  const data = await call("get_data_snapshot");
  await call("apply_data_action", [{ contractVersion: 1, requestId: "p2-select", revision: data.revision,
    action: { type: "collection_save", name: "Транспорт" } }]);
  await page.reload();
  await nav(page, "Дайджест").click();
  await expect(page.getByRole("heading", { name: firstInterest, exact: true })).toBeVisible();
  const actions = page.getByRole("button", { name: /Действия с публикацией/ });
  await actions.click();
  await page.getByRole("menuitem", { name: "Закрепить", exact: true }).click();
  await expect(page.getByText("Закреплено", { exact: true })).toBeVisible();
  await actions.click();
  await page.getByRole("menuitem", { name: "Транспорт", exact: true }).click();
  await expect.poll(async () => (await call("get_discovery", ["interests-sample-0000"])).items[0].collections.length).toBe(1);
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: info.outputPath("digest-" + width + ".png"), animations: "disabled" });
  }
  await page.getByRole("button", { name: primaryTitle, exact: true }).click();
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  await expect(page.getByRole("button", { name: "Полезно", exact: true })).toBeVisible();
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: info.outputPath("reader-interest-" + width + ".png"), animations: "disabled" });
  }
  await page.getByRole("button", { name: "Полезно", exact: true }).click();
  await expect(page.getByText(/Пример сохранён/)).toBeVisible();
  expect((await call("get_pipeline_state")).settings.interestProfiles[0].positiveExamples).toContain(primaryTitle);
  const nextPage = await call("get_discoveries_page", [200, 50]);
  expect(nextPage.items.length).toBeGreaterThanOrEqual(25);
});

for (const [width, height] of sizes) {
  test("interest editor fits " + width + "×" + height, async ({ page }, info) => {
    await page.setViewportSize({ width, height });
    const longName = "Энергоэффективность".repeat(4);
    await call("configure_pipeline", [{ interestProfiles: Array.from({ length: 19 }, (_, index) => ({
      name: index ? "Интерес " + index : longName, description: "Учебное описание ".repeat(27),
      priority: "medium", enabled: true,
    })) }]);
    await open(page);
    await settings(page);
    await expect(page.getByRole("listitem").filter({ hasText: longName })).toHaveCount(1);
    await page.screenshot({ path: info.outputPath("interests.png"), animations: "disabled" });
    await page.getByRole("button", { name: "Редактировать " + longName }).click();
    await next(page).click();
    const dialog = page.getByRole("dialog");
    expect(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1 &&
      node.getBoundingClientRect().right <= window.innerWidth + 1)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await expect(next(page)).toBeInViewport();
    await page.screenshot({ path: info.outputPath("wizard.png"), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  });
}
