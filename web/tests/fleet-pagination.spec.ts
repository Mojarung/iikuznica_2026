import { expect, test } from "@playwright/test";

test("реестр раскрывает по 12 и ищет машину среди всех страниц", async ({ page }) => {
  const vehicles = Array.from({ length: 27 }, (_, i) => ({
    vehicle_id: "TEST-" + String(i + 1).padStart(2, "0"), garage_no: "Г-" + i,
    make: "МАЗ", model: "МАЗ-5337", engine_model: "ЯМЗ-236М2",
    category: i < 14 ? "normal" : "attention", reason: "", latest: { session_id: "S-" + i, checked_at: "2026-11-19T14:50:00+03:00", status: "normal" },
  }));
  await page.route("**/api/fleet", route => route.fulfill({ json: {
    vehicles, counts: { normal: 14, attention: 13, quarantine: 0 },
  } }));
  await page.route("**/api/fleet/*", route => {
    const id = new URL(route.request().url()).pathname.split("/").pop();
    return route.fulfill({ json: { vehicle: vehicles.find(v => v.vehicle_id === id), sessions: [], tickets: [] } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Парк", exact: true }).click();
  const register = page.getByRole("region", { name: "Очередь машин" });
  const rows = register.getByRole("listitem");
  const more = register.getByRole("button", { name: "Показать ещё" });
  await expect(rows).toHaveCount(12);
  await more.focus();
  await more.press("Enter");
  await expect(rows).toHaveCount(24);
  await expect(rows.nth(12).getByRole("button")).toBeFocused();
  await rows.nth(12).getByRole("button").press("Enter");
  await page.getByRole("button", { name: "Вернуться к списку" }).click();
  await expect(rows.nth(12).getByRole("button")).toBeFocused();
  await page.getByRole("button", { name: "Требует внимания", exact: true }).click();
  await expect(rows).toHaveCount(12);
  await more.click();
  await expect(rows).toHaveCount(13);
  await expect(more).toHaveCount(0);
  await expect(rows.last().getByRole("button")).toBeFocused();
  await page.getByRole("button", { name: "Все", exact: true }).click();
  await expect(rows).toHaveCount(12);
  const search = page.getByRole("searchbox", { name: "Поиск в парке" });
  await search.fill("TEST-27");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("TEST-27");
  await search.fill("");
  await expect(rows).toHaveCount(12);
});

