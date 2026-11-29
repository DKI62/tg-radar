import { test, expect as baseExpect, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
const qa = "../docs/qa/sources1/";
mkdirSync(qa, { recursive: true });

const expect = baseExpect.configure({ timeout: 15000 });
test.setTimeout(90000);

async function nativeFixture(page: Page) {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "userAgent", {
      value: navigator.userAgent + " TG-Radar-Native/1.0",
    });
    const api = Object.fromEntries(
      [
        "get_app_info",
        "get_runtime_status",
        "get_data_snapshot",
        "apply_data_action",
        "get_discoveries_page",
        "start_source_scan",
        "get_source_scan",
        "cancel_source_scan",
        "get_pipeline_state",
        "pipeline_command",
        "configure_pipeline",
      ].map((method) => [
        method,
        async (...args: unknown[]) => {
          const response = await fetch("http://127.0.0.1:8766/", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ method, args }),
          });
          return response.json();
        },
      ]),
    );
    Object.assign(window, { pywebview: { api } });
  });
}
const nav = (page: Page, name: string) =>
  page.getByRole("navigation").getByRole("button", { name, exact: true });
async function add(page: Page, name: string, url: string) {
  await page.getByText("Добавить источник", { exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название", { exact: true }).fill(name);
  await dialog.getByLabel("Адрес RSS / Atom").fill(url);
  await page.screenshot({ path: qa + "browser-add-source.png" });
  await dialog.getByRole("button", { name: "Сохранить источник" }).click();
  await expect(dialog).toBeHidden();
}
async function scanCard(page: Page, name: string) {
  await page
    .getByRole("region", { name, exact: true })
    .getByRole("button", { name: "Проверить источник", exact: true })
    .click();
  await expect(page.getByTestId("real-optical-scanner")).toBeVisible();
  await page.screenshot({ path: qa + "browser-active-scan.png" });
  await expect(
    page.getByRole("button", { name: "К находкам", exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: qa + "browser-completed-scan.png" });
}

test("public source import, repeated scan and persistent review/note/digest survive profile reopen", async ({
  page,
}) => {
  await nativeFixture(page);
  await page.goto("/");
  await nav(page, "Источники").click();
  await add(page, "E2E public feed", "https://example.org/e2e-feed");
  const card = page.getByRole("region", {
    name: "E2E public feed",
    exact: true,
  });
  await card.getByRole("switch").click();
  await expect(card.getByRole("switch")).not.toBeChecked();
  // Explicit selected-source checks are allowed while automatic selection is disabled.
  await card.getByRole("button", { name: "Тест соединения" }).click();
  await expect(page.getByTestId("real-optical-scanner")).toHaveAttribute(
    "data-status",
    "completed",
  );
  await page.getByRole("button", { name: "Закрыть", exact: true }).click();
  await scanCard(page, "E2E public feed");
  await expect(page.locator(".real-scan-results")).toContainText("1 новых");
  await page.getByRole("button", { name: "К находкам", exact: true }).click();
  await expect(
    page.getByRole("listitem").filter({ hasText: "Offline Python release" }),
  ).toHaveCount(1);
  const reader = page.getByRole("region", { name: "Панель чтения" });
  await expect(
    reader.getByRole("heading", { name: "Offline Python release" }),
  ).toBeVisible();
  await expect(reader.getByText("Кратко из источника")).toBeVisible();
  await page.screenshot({ path: qa + "browser-real-reader.png" });
  await reader.getByRole("tab", { name: "Читать", exact: true }).click();
  await expect(reader.getByText("Текст, предоставленный источником")).toBeVisible();
  await page.screenshot({ path: qa + "browser-no-fulltext.png" });
  await reader
    .getByRole("button", { name: "Показать заметки", exact: true })
    .click();
  await reader.getByLabel("Мои заметки").fill("Persistent real note");
  await reader
    .getByRole("button", { name: "Сохранить заметку", exact: true })
    .click();
  await expect(page.locator(".statusbar")).toContainText("изменения сохранены");
  await reader.getByLabel("Назначить коллекции").click();
  await page
    .getByRole("menuitem", { name: "MCP & Skills", exact: true })
    .click();
  await reader
    .getByRole("button", { name: "Добавить в дайджест", exact: true })
    .click();
  await nav(page, "Дайджест").click();
  await page
    .getByRole("button", { name: "Завершить обзор", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Завершить без очистки", exact: true })
    .click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 0");
  await page.request.post("http://127.0.0.1:8766/", {
    data: { method: "reopen" },
  });
  await page.reload();
  await nav(page, "Источники").click();
  await expect(
    page
      .getByRole("region", { name: "E2E public feed", exact: true })
      .getByRole("switch"),
  ).not.toBeChecked();
  await scanCard(page, "E2E public feed");
  await expect(page.locator(".real-scan-results")).toContainText(
    "Без изменений · 304",
  );
  await expect(page.locator(".real-scan-results")).toContainText("0 новых");
  await page.getByRole("button", { name: "К находкам", exact: true }).click();
  await expect(page.getByRole("listitem").filter({hasText:"Offline Python release"})).toHaveCount(0);
  await nav(page,"Коллекции").click();
  await page.locator(".library-rows").getByRole("button",{name:/^MCP & Skills/}).click();
  await expect(
    page.getByRole("listitem").filter({ hasText: "Offline Python release" }),
  ).toHaveCount(1);
  await reader
    .getByRole("button", { name: "Показать заметки", exact: true })
    .click();
  await expect(reader.getByLabel("Мои заметки")).toHaveValue(
    "Persistent real note",
  );
  await expect(
    reader.getByRole("button", { name: "MCP & Skills", exact: true }),
  ).toBeVisible();
  await reader
    .getByRole("button", { name: "Добавить в дайджест", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "завершённую подборку" }),
  ).toBeVisible();
  await nav(page, "Источники").click();
  await add(page, "E2E unavailable feed", "https://example.org/unavailable");
  await page
    .getByRole("region", { name: "E2E public feed", exact: true })
    .getByRole("switch")
    .click();
  await page.getByRole("button", { name: "Собрать новости", exact: true }).click();
  await page.getByRole("button", { name: "Начать сбор", exact: true }).click();
  await expect(page.getByTestId("collection-scanner")).toHaveAttribute("data-status", "partial");
  await expect(page.getByRole("dialog").getByText("Ошибок", {exact:true}).locator("..")).toContainText("1");
  await page.screenshot({ path: qa + "browser-partial-scan.png" });
  await page.getByRole("dialog").getByRole("button", { name: "Закрыть", exact: true }).click();
  await expect(page.getByRole("region", {name:"E2E unavailable feed"}).getByText("Fixture HTTP 404", {exact:true})).toBeVisible();
});

test("browser source management is labelled and network controls stay disabled", async ({
  page,
}) => {
  await page.goto("/");
  await nav(page, "Источники").click();
  await add(page, "Browser configured feed", "https://example.org/browser");
  const card = page.getByRole("region", {
    name: "Browser configured feed",
    exact: true,
  });
  await expect(
    card.getByRole("button", { name: "Тест соединения" }),
  ).toBeDisabled();
  await expect(
    card.getByRole("button", { name: "Проверить источник", exact: true }),
  ).toBeDisabled();
  await expect(page.getByText("Подключение аккаунта доступно в Windows desktop-приложении.")).toBeVisible();
  await page
    .getByRole("button", { name: "Запустить проверку", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText(
    "Демонстрационный режим · без подключения к сети",
  );
  await page
    .getByRole("button", { name: "Отменить проверку", exact: true })
    .click();
});
