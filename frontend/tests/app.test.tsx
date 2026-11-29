import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { StoreProvider } from "@/app/store";
import { App } from "@/app/App";
beforeEach(() => {
  localStorage.clear();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
});
it("loads in browser mode, searches and updates selected reader", () => {
  render(
    <StoreProvider>
      <App />
    </StoreProvider>,
  );
  expect(
    screen.getByRole("heading", { name: "Обзор" }),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Поиск находок"), {
    target: { value: "SmallLM" },
  });
  const list = screen.getByRole("list", { name: "Публикации" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(1);
  fireEvent.click(within(list).getByRole("button", { pressed: false }));
  expect(
    screen.getByRole("region", { name: "Панель чтения" }),
  ).toHaveTextContent("SmallLM");
});
it("opens keyboard search and navigates to settings", () => {
  render(
    <StoreProvider>
      <App />
    </StoreProvider>,
  );
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Настройки" }));
  expect(screen.getByRole("heading", { name: "Настройки" })).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
it("keeps one overview with its publication list and reader", () => {
  render(<StoreProvider><App/></StoreProvider>);
  const navigation = screen.getByRole("navigation", {name:"Главная навигация"});
  expect(within(navigation).queryByRole("button", {name:"Находки"})).not.toBeInTheDocument();
  expect(within(navigation).getByRole("button", {name:"На проверку"})).toBeVisible();
  expect(screen.getByRole("list", {name:"Публикации"})).toBeVisible();
  expect(screen.getByRole("region", {name:"Панель чтения"})).toBeVisible();
});
