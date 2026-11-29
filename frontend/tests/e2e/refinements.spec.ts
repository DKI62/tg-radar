import { test, expect, type Page } from "@playwright/test";
const qa = "../docs/qa/ui1-1/";
const reader = (page: Page) =>
  page.getByRole("region", { name: "Панель чтения" });
async function read(page: Page) {
  await page.getByRole("tab", { name: "Читать", exact: true }).click();
  await page
    .getByRole("button", { name: "Фокусное чтение", exact: true })
    .click();
}
async function readingChoice(page: Page, name: string) {
  await page
    .getByRole("button", { name: "Настройки чтения", exact: true })
    .click();
  await page.getByRole("menuitem", { name, exact: true }).click();
  await expect(page.getByRole("menu")).toHaveCount(0);
}
test.beforeEach(async ({ page }) => {
  await page.goto("/");
});
test("medium sidebar can explicitly expand and collapse, and auto layout can be restored", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await expect(page.locator(".sidebar")).toHaveClass(/collapsed/);
  await page
    .getByRole("button", { name: "Развернуть меню", exact: true })
    .click();
  await expect(page.locator(".sidebar")).not.toHaveClass(/collapsed/);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page
    .getByRole("button", { name: "Свернуть меню", exact: true })
    .click();
  await expect(page.locator(".sidebar")).toHaveClass(/collapsed/);
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "Настройки", exact: true })
    .click();
  await page.getByRole("switch", { name: "Автосворачивание меню" }).check();
  await page.setViewportSize({ width: 1600, height: 900 });
  await expect(page.locator(".sidebar")).not.toHaveClass(/collapsed/);
});
test("immersive reading uses the canvas with width and typography presets", async ({
  page,
}) => {
  await expect(reader(page).getByRole("textbox")).toHaveCount(0);
  await read(page);
  await expect(page.locator(".topbar")).toBeHidden();
  await expect(page.locator(".sidebar")).toBeHidden();
  await expect(page.locator(".discovery-pane")).toBeHidden();
  const viewport = page.viewportSize()!;
  expect(
    (await page.locator(".reader-scroll").boundingBox())!.height,
  ).toBeGreaterThan(viewport.height * 0.8);
  for (const [name, px] of [
    ["Узкая", 640],
    ["Комфортная", 760],
    ["Широкая", 920],
  ] as const) {
    await readingChoice(page, `${name} · ${px} px`);
    await expect(reader(page)).toHaveCSS("--reading-width", `${px}px`);
    expect(
      (await page.locator(".article-content").boundingBox())!.width,
    ).toBeLessThanOrEqual(px + 1);
  }
  for (const [name, px] of [
    ["S", 15],
    ["M", 17],
    ["L", 19],
    ["XL", 21],
  ] as const) {
    await readingChoice(page, `${name} · ${px} px`);
    await expect(page.locator(".article-content p").first()).toHaveCSS(
      "font-size",
      `${px}px`,
    );
  }
  await readingChoice(page, "M · 17 px");
  await readingChoice(page, "Комфортная · 760 px");
  await page.screenshot({ path: qa + "focus-reading.png" });
  await page.getByRole("button", { name: "Действия чтения" }).click();
  await page
    .getByRole("menuitem", { name: "Показать заметки", exact: true })
    .click();
  await page
    .getByLabel("Мои заметки")
    .fill("Проверить требования и разрешения перед экспериментом.");
  await expect(
    page.getByRole("complementary", { name: "Заметка к статье" }),
  ).toBeVisible();
  await page.screenshot({ path: qa + "focus-notes-expanded.png" });
  await page
    .getByRole("button", { name: "Скрыть заметки", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(page.locator(".topbar")).toBeVisible();
  await page
    .getByRole("button", { name: "Показать заметки", exact: true })
    .click();
  await expect(page.getByLabel("Мои заметки")).toHaveValue(
    "Проверить требования и разрешения перед экспериментом.",
  );
});
test("active tab and scroll survive focus and unrelated classification", async ({
  page,
}) => {
  await page.getByRole("tab", { name: "Анализ", exact: true }).click();
  await page
    .getByRole("button", { name: "Фокусное чтение", exact: true })
    .click();
  await expect(
    page.getByRole("tab", { name: "Анализ", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Escape");
  await read(page);
  await page.locator(".reader-scroll").evaluate((el) => (el.scrollTop = 310));
  const before = await page
    .locator(".reader-scroll")
    .evaluate((el) => el.scrollTop);
  await page.getByRole("button", { name: "Действия чтения" }).click();
  await page
    .getByRole("menuitem", { name: "В избранное", exact: true })
    .click();
  expect(
    await page.locator(".reader-scroll").evaluate((el) => el.scrollTop),
  ).toBe(before);
  await page.keyboard.press("Escape");
  expect(
    await page.locator(".reader-scroll").evaluate((el) => el.scrollTop),
  ).toBeGreaterThan(200);
});
test("custom select has dark portal, keyboard navigation, escape and outside dismissal", async ({
  page,
}) => {
  const sorting = page.getByRole("combobox", {
    name: "Сортировка",
    exact: true,
  });
  await sorting.focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("listbox")).toBeVisible();
  await expect(page.getByRole("listbox")).toHaveCSS(
    "background-color",
    "rgb(35, 42, 49)",
  );
  const box = (await page.getByRole("listbox").boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  await page.screenshot({ path: qa + "custom-dropdown.png" });
  await page.keyboard.press("End");
  await expect(
    page.getByRole("option", { name: "По приоритету", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(sorting).toContainText("По приоритету");
  await sorting.click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("listbox")).toHaveCount(0);
  await expect(sorting).toBeFocused();
  await sorting.click();
  const outside = (await page.locator(".workspace-title h1").boundingBox())!;
  await page.mouse.click(
    outside.x + outside.width / 2,
    outside.y + outside.height / 2,
  );
  await expect(page.getByRole("listbox")).toHaveCount(0);
});
test("toast remains compact, pauses on hover and performs actual undo", async ({
  page,
}) => {
  const before=await reader(page).getByRole('button',{name:'Избранное',exact:true}).getAttribute('aria-pressed');
  await reader(page)
    .getByRole("button", { name: "Избранное", exact: true })
    .click();
  const toast = page.getByTestId("toast");
  await expect(toast).toBeVisible();
  expect((await toast.boundingBox())!.height).toBeLessThan(85);
  await toast.hover();
  await page.screenshot({ path: qa + "toast-visible.png" });
  await toast.getByRole("button", { name: "Отменить", exact: true }).click();
  await expect(
    reader(page).getByRole("button", { name: "Избранное", exact: true }),
  ).toHaveAttribute("aria-pressed", before!);
  await page.mouse.move(10, 10);
  await expect(toast).toHaveCount(0, { timeout: 5000 });
});
test("optical beam actually moves and phases, cancellation, repeat and completion agree", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  const scanner = page.getByTestId("optical-scanner");
  await expect(scanner).toHaveAttribute("data-status", "running");
  await expect(page.getByRole("dialog")).toHaveCSS("opacity", "1");
  const beam = page.locator(".optical-beam");
  const first = await beam.evaluate((el) => getComputedStyle(el).transform);
  await expect
    .poll(() => beam.evaluate((el) => getComputedStyle(el).transform))
    .not.toBe(first);
  await page.screenshot({ path: qa + "optical-active.png" });
  await expect(scanner).toHaveAttribute("data-phase", "2");
  await page.screenshot({ path: qa + "optical-phase-2.png" });
  await page.getByRole("button", { name: "Отменить проверку" }).click();
  await expect(scanner).toHaveAttribute("data-status", "cancelled");
  await expect(beam).toHaveCSS("animation-name", "none");
  const count = await page.locator(".scan-counter").innerText();
  await page.getByRole("button", { name: "Повторить проверку" }).click();
  await expect(scanner).toHaveAttribute("data-phase", "0");
  await expect(page.locator(".scan-counter")).not.toHaveText(count);
  await expect(scanner).toHaveAttribute("data-status", "completed", {
    timeout: 12000,
  });
  await expect(page.getByRole("progressbar")).toHaveAttribute(
    "aria-valuenow",
    "100",
  );
  await expect(beam).toHaveCount(0);
  await expect(page.getByText("Полезное — на виду.")).toBeVisible();
  await page.screenshot({ path: qa + "optical-completed.png" });
  await page
    .getByRole("button", { name: "К результатам", exact: true })
    .click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
});
test("reduced motion freezes optical motion while text progress continues", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: "Запустить проверку" }).click();
  const scanner = page.getByTestId("optical-scanner");
  await expect(scanner).toHaveAttribute("data-status", "running");
  await expect(page.locator(".optical-beam")).toHaveCSS(
    "animation-name",
    "none",
  );
  await expect(scanner).toHaveAttribute("data-phase", "1");
  await page.getByRole("button", { name: "Отменить проверку" }).click();
  await expect(scanner).toHaveAttribute("data-status", "cancelled");
});
test("actual resize transitions keep reader and focus usable at every requested width", async ({
  page,
}) => {
  for (const [width, height] of [
    [1920, 1080],
    [1600, 900],
    [1366, 768],
    [1100, 720],
    [900, 700],
  ]) {
    await page.setViewportSize({ width, height });
    if (
      width <= 1100 &&
      (await page
        .getByRole("button", { name: "К списку", exact: true })
        .isVisible())
    )
      await page.getByRole("button", { name: "К списку", exact: true }).click();
    await page.locator("#select-demo-001").click();
    await expect(reader(page)).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    if (width <= 1100) {
      await expect(page.locator(".discovery-pane")).toBeHidden();
      await expect(
        page.getByRole("button", { name: "К списку", exact: true }),
      ).toBeVisible();
    }
    await page.getByRole("tab", { name: "Читать", exact: true }).click();
    await page
      .getByRole("button", { name: "Фокусное чтение", exact: true })
      .click();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await expect(
      page.getByRole("button", { name: "К обзору", exact: true }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    if (width <= 1100) await page.locator("#select-demo-001").click();
    if (width === 1366)
      await page.screenshot({ path: qa + "medium-reader.png" });
    if (width === 900) {
      await page.screenshot({ path: qa + "narrow-reader.png" });
      await page.getByRole("button", { name: "К списку", exact: true }).click();
      await page.screenshot({ path: qa + "narrow-discoveries.png" });
    }
  }
});
test("capture polished digest without changing export or cleanup behavior", async ({
  page,
}) => {
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "Дайджест", exact: true })
    .click();
  const title = (await page.locator('.page-intro strong').textContent())?.trim();
  expect(title).toMatch(/^(Утренний|Дневной|Вечерний|Ночной) обзор$/);
  await expect(page.getByTestId("digest-preview").getByRole("heading", { name: title!, exact:true })).toBeVisible();
  await page.screenshot({ path: qa + "digest-preview.png" });
  await page
    .getByRole("button", { name: "Завершить обзор", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Защищено");
  await page.getByRole("button", { name: "Отмена", exact: true }).click();
  await expect(page.getByTestId("digest-count")).toHaveText("Выбрано: 2");
});
