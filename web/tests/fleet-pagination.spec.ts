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
  const end = register.getByRole("status");
  await expect(rows).toHaveCount(12);
  await end.scrollIntoViewIfNeeded();

  await expect(rows).toHaveCount(24);

  await rows.nth(12).getByRole("button").press("Enter");
  await page.getByRole("button", { name: "Вернуться к списку" }).click();

  await page.getByRole("checkbox", { name: "Норма", exact: true }).uncheck();
  await expect(rows).toHaveCount(12);
  await end.scrollIntoViewIfNeeded();
  await expect(rows).toHaveCount(13);
  await expect(end).toHaveText("13 из 13 ТС");

  await page.getByRole("checkbox", { name: "Норма", exact: true }).check();
  await expect(rows).toHaveCount(12);
  const search = page.getByRole("combobox", { name: "Поиск в парке" });
  await search.fill("моз");
  await expect(page.getByRole("option", { name: "МАЗ", exact: true })).toBeVisible();
  await search.press("ArrowDown");
  await search.press("Enter");
  await expect(search).toHaveValue("МАЗ");
  await search.fill("TEST-27");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("TEST-27");
  await search.fill("");
  await expect(rows).toHaveCount(12);
});

