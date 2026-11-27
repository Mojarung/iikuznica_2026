import { createServer, type Server } from "node:http";
import { writeFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

const address = process.env.PHOTO_E2E_URL;
const live = process.env.PHOTO_E2E_MODE === "live";
const manual = process.env.PHOTO_E2E_MODE === "manual";
const pump = { view: "local", part: "possible_water_pump", trace: "possible_moisture" };
const unclear = { view: "dark_or_blurry", part: "unknown", trace: "unclear" };

function jpegWidth(jpeg: Buffer) {
  for (let offset = 2; jpeg[offset] === 0xff;) {
    const marker = jpeg[offset + 1];
    if ([0xc0, 0xc1, 0xc2].includes(marker)) return jpeg.readUInt16BE(offset + 7);
    offset += jpeg.readUInt16BE(offset + 2) + 2;
  }
  throw new Error("No JPEG frame marker");
}

async function testImage(page: Page, width: number, height: number, mimeType: "image/png" | "image/jpeg") {
  const encoded = await page.evaluate(({ width, height, mimeType }) => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d")!;
    context.fillStyle = width > height ? "#7b8b93" : "#171918";
    context.fillRect(0, 0, width, height);
    context.fillStyle = "#46535b";
    context.fillRect(width / 4, height / 4, width / 2, height / 3);
    return canvas.toDataURL(mimeType).split(",")[1];
  }, { width, height, mimeType });
  return { name: mimeType === "image/png" ? "test.png" : "test.jpg", mimeType, buffer: Buffer.from(encoded, "base64") };
}

async function selectVehicle(page: Page, number: string) {
  await page.getByRole("button", { name: /Сменить машину|Выбрать машину/ }).click();
  const picker = page.getByRole("dialog", { name: "Выбрать машину" });
  await picker.getByRole("searchbox", { name: "Поиск машины" }).fill(number);
  await picker.getByRole("button", { name: new RegExp(number) }).click();
}

async function startChat(page: Page) {
  await page.goto("/");
  await selectVehicle(page, "O727CA198");
  await page.getByRole("button", { name: /^Дата проверки/ }).click();
  await page.getByRole("dialog", { name: "Выбрать проверку" }).getByRole("button", { name: /S-0051/ }).click();
  await expect(page.getByRole("button", { name: "Добавить фото", exact: true })).toBeVisible();
}

async function ask(page: Page, question: string) {
  await page.getByRole("textbox", { name: "Вопрос механику" }).fill(question);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
}

async function submitVehiclePhoto(page: Page) {
  const origin = page.getByRole("radio", { name: "С этой машины" });
  if (!(await origin.isChecked())) await origin.check();
  await page.getByRole("button", { name: "Отправить на фотоосмотр" }).click();
}

async function openSource(page: Page, num: number) {
  await page.getByRole("button", { name: new RegExp("PDF " + num) }).last().click();
  await expect(page.getByRole("button", { name: /Вернуться к диалогу/i })).toBeVisible();
}

test.describe("Фотоосмотр через браузер и реальный API", () => {
  test.skip(!address, "Set PHOTO_E2E_URL to a running full-stack stand");
  test.use({ baseURL: address });
  test.describe.configure({ mode: "serial" });
  let oracle: Server | undefined;

  test.beforeAll(async () => {
    if (live || manual) return;
    oracle = createServer(async (req, res) => {
      try {
        if (req.method !== "POST" || req.url !== "/api/chat") throw new Error("Unexpected request");
        const chunks: Buffer[] = [];
        for await (const chunk of req) chunks.push(chunk);
        const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
        const jpeg = Buffer.from(payload.messages[0].images[0], "base64");
        const observation = jpegWidth(jpeg) === 320 ? pump : unclear;
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ message: { content: JSON.stringify(observation) } }));
      } catch {
        res.writeHead(400);
        res.end();
      }
    });
    await new Promise<void>((resolve, reject) => {
      oracle!.once("error", reject);
      oracle!.listen(Number(process.env.PHOTO_FIXTURE_PORT ?? 19034), process.env.PHOTO_FIXTURE_HOST ?? "127.0.0.1", resolve);
    });
  });

  test.afterAll(async () => {
    if (oracle?.listening) await new Promise<void>((resolve, reject) => oracle!.close(err => err ? reject(err) : resolve()));
  });

  test("снимок, подтверждение, PDF и продолжение обычного разговора", async ({ page }, info) => {
    test.skip(live || manual, "Controlled branch checks use the HTTP fixture");
    test.setTimeout(90_000);
    await startChat(page);
    await ask(page, "Как проверить зазор клапанов?");
    await expect(page.getByRole("log").getByText(/PDF 173/).last()).toBeVisible({ timeout: 15_000 });
    await page.getByLabel("Файл для фотоосмотра").setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
    await expect(page.getByAltText("Предпросмотр фото")).toBeVisible();
    await page.getByRole("textbox", { name: "Заметка к снимку" }).fill("На корпусе вижу влажный след.");
    await submitVehiclePhoto(page);
    const log = page.getByRole("log");
    const confirm = page.getByRole("button", { name: "Подтвердить насос" });
    await expect(confirm).toBeVisible();
    await expect(confirm).toHaveAccessibleDescription(/ЯМЗ-536.*O727CA198.*Добавить фото/);
    await expect(log.getByText(/Подтверждение относится к двигателю ЯМЗ-536 машины O727CA198/)).toBeVisible();
    await expect(log.getByText("На корпусе вижу влажный след.")).toBeVisible();
    await expect(log.getByText(/Фото добавлено/)).toBeVisible();
    await expect(log.getByText(/Аудиопроверка/)).toBeVisible();
    await expect(log.getByText(/PDF 162/)).toHaveCount(0);
    await page.screenshot({ path: info.outputPath("photo-candidate.png") });

    await ask(page, "А на прогретом?");
    await expect(log.getByText(/не ранее чем через один час|не ранее чем через 1 час/i).last()).toBeVisible({ timeout: 15_000 });
    await expect(log.getByText(/PDF 173/)).toHaveCount(2);
    await page.route("**/photos/*/confirmation", async route => {
      const committed = await route.fetch();
      expect(committed.status()).toBe(200);
      await route.abort("failed");
    }, { times: 1 });
    await confirm.click();
    await expect(log.getByText(/конденсатом/)).toBeVisible();
    await expect(log.getByText(/PDF 162/)).toBeVisible();
    await expect(log.getByText("Подтвердить насос", { exact: true })).toHaveCount(1);
    await page.screenshot({ path: info.outputPath("photo-confirmed.png") });
    await ask(page, "А на прогретом?");
    await expect(log.getByText(/PDF 173/)).toHaveCount(3, { timeout: 15_000 });
    await expect(log.getByText(/Уточните, для какого узла/)).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Результат осмотра" }).check();
    await page.getByLabel("Что подтверждено").selectOption("visible_moisture");
    await page.getByRole("textbox", { name: "Результат осмотра" }).fill("Две капли за 3 минуты.");
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await expect(log.getByText("Две капли за 3 минуты.")).toBeVisible();
    await page.getByLabel("Файл для фотоосмотра").setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
    await page.getByRole("radio", { name: "С этой машины" }).check();
    await page.getByRole("checkbox", { name: "Это тот же насос" }).check();
    await submitVehiclePhoto(page);
    await expect(log.getByText(/определить место выхода и тип жидкости/)).toBeVisible();
    await expect(log.getByText(/PDF 223/)).toHaveCount(0);
    await page.getByRole("checkbox", { name: "Результат осмотра" }).check();
    await page.getByLabel("Что подтверждено").selectOption("coolant_from_drain");
    await page.getByRole("textbox", { name: "Результат осмотра" }).fill("ОЖ выходит именно из нижнего дренажа.");
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await expect(log.getByText(/PDF 223/)).toBeVisible();
    await expect(log.getByText(/руководство указывает замену/)).toBeVisible();
    const transcript = await log.innerText();
    expect(transcript.indexOf("Как проверить зазор клапанов?")).toBeLessThan(transcript.indexOf("На корпусе вижу влажный след."));
    expect(transcript.indexOf("На корпусе вижу влажный след.")).toBeLessThan(transcript.indexOf("При очном осмотре"));
    await page.screenshot({ path: info.outputPath("photo-chat.png") });

    await page.reload();
    await expect(log.getByText("На корпусе вижу влажный след.")).toBeVisible();
    await log.getByText("На корпусе вижу влажный след.").scrollIntoViewIfNeeded();
    await expect(log.getByText("Две капли за 3 минуты.")).toBeVisible();
    await log.getByRole("button", { name: "Увеличить снимок" }).first().click();
    await expect(page.getByRole("dialog", { name: "Снимок для осмотра" })).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "Закрыть" }).click();
    await openSource(page, 223);
    await expect(page.getByRole("img", { name: /страница 223/i })).toBeVisible();
    await writeFile(info.outputPath("transcript.txt"), transcript);
    await info.attach("переписка", { body: Buffer.from(transcript), contentType: "text/plain; charset=utf-8" });
    await page.screenshot({ path: info.outputPath("pdf223.png") });
  });

  test("плохой PNG, отказ механика и смена машины", async ({ page }, info) => {
    test.skip(live || manual, "Controlled branch checks use the HTTP fixture");
    await startChat(page);
    const input = page.getByLabel("Файл для фотоосмотра");
    await input.setInputFiles(await testImage(page, 240, 320, "image/png"));
    await submitVehiclePhoto(page);
    const log = page.getByRole("log");
    await expect(log.getByText(/Переснимите при хорошем освещении/)).toBeVisible();
    await expect(log.getByText(/PDF 162/)).toHaveCount(0);
    await input.setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
    await submitVehiclePhoto(page);
    await page.getByRole("button", { name: "Другой узел" }).click();
    await expect(log.getByText(/Сфотографируйте водяной насос и участок под ним/)).toBeVisible();
    await expect(log.getByText(/PDF 162/)).toHaveCount(0);
    await page.screenshot({ path: info.outputPath("photo-retake.png") });
    await input.setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
    await expect(page.getByAltText("Предпросмотр фото")).toBeVisible();
    await selectVehicle(page, "B418HK98");
    await page.getByRole("alertdialog").getByRole("button", { name: "Продолжить без отправки" }).click();
    await expect(page.getByAltText("Предпросмотр фото")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Добавить фото", exact: true })).toHaveCount(0);
  });

  test("новый осмотр не наследует несохранённый результат после отказа", async ({ page }) => {
    test.skip(live || manual, "Controlled branch checks use the HTTP fixture");
    await startChat(page);
    const log = page.getByRole("log");
    const photoInput = page.getByLabel("Файл для фотоосмотра");
    const resultMode = page.getByRole("checkbox", { name: "Результат осмотра" });
    const finding = page.getByLabel("Что подтверждено");

    async function upload(caption: string, linked = false) {
      await photoInput.setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
      await page.getByRole("radio", { name: "С этой машины" }).check();
      if (linked) await page.getByRole("checkbox", { name: "Это тот же насос" }).check();
      await page.getByRole("textbox", { name: "Заметка к снимку" }).fill(caption);
      const response = page.waitForResponse(item => item.url().endsWith("/photo-messages"));
      await submitVehiclePhoto(page);
      await expect(log.getByText(caption, { exact: true })).toBeVisible();
      return (await response).json();
    }

    async function confirmPump() {
      const response = page.waitForResponse(item => item.url().endsWith("/confirmation"));
      await page.getByRole("button", { name: "Подтвердить насос" }).click();
      const confirmed = await (await response).json();
      return confirmed.photo_inspection.confirmed_step.photo_id;
    }

    await upload("Первый насос.");
    const firstRoot = await confirmPump();
    await resultMode.check();
    await finding.selectOption("coolant_from_drain");

    await photoInput.setInputFiles({ name: "broken.jpg", mimeType: "image/jpeg", buffer: Buffer.from("invalid") });
    const failed = page.waitForResponse(item => item.url().endsWith("/photo-messages"));
    await submitVehiclePhoto(page);
    expect((await failed).status()).toBe(422);
    await page.getByRole("button", { name: "Убрать", exact: true }).click();
    await resultMode.check();
    await expect(finding).toHaveValue("coolant_from_drain");

    await upload("Пробный общий план.");
    await page.getByRole("button", { name: "Другой узел" }).click();
    await expect(log.getByRole("button", { name: "Добавить новое фото" })).toBeVisible();

    const note = "Нижнее дренажное отверстие осталось вне кадра.";
    await upload(note);
    const newRoot = await confirmPump();
    expect(newRoot).not.toBe(firstRoot);
    await expect(resultMode).not.toBeChecked();
    await resultMode.check();
    await expect(finding).toHaveValue("unclear");
    await page.getByRole("textbox", { name: "Результат осмотра" }).fill(note);
    const result = page.waitForResponse(item => item.url().endsWith("/results"));
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    const saved = await result;
    expect(saved.request().postDataJSON().finding).toBe("unclear");
    expect((await saved.json()).messages.at(-1).evidence.map((item: { pdf_page: number }) => item.pdf_page)).toEqual([162]);
    await expect(log.getByText(note, { exact: true })).toHaveCount(2);

    await page.reload();
    await expect(log.getByText(/PDF 162/).last()).toBeVisible();
    await expect(log.getByText(/PDF 223/)).toHaveCount(0);
    await resultMode.check();
    await finding.selectOption("dry_trace");
    const followup = await upload("Другой ракурс того же насоса.", true);
    expect(followup.photo_inspection.confirmed_step.photo_id).toBe(newRoot);
    await resultMode.check();
    await expect(finding).toHaveValue("dry_trace");
  });

  test("поправка показывает актуальное наблюдение и его кадр после переоткрытия", async ({ page }, info) => {
    test.skip(live || manual, "Controlled branch checks use the HTTP fixture");
    await startChat(page);
    const log = page.getByRole("log");

    async function upload(caption: string, linked = false) {
      await page.getByLabel("Файл для фотоосмотра").setInputFiles(await testImage(page, 320, 240, "image/jpeg"));
      await page.getByRole("radio", { name: "С этой машины" }).check();
      if (linked) await page.getByRole("checkbox", { name: "Это тот же насос" }).check();
      await page.getByRole("textbox", { name: "Заметка к снимку" }).fill(caption);
      await submitVehiclePhoto(page);
      await expect(log.getByText(caption, { exact: true })).toBeVisible();
    }

    async function record(finding: string, note: string) {
      await page.getByRole("checkbox", { name: "Результат осмотра" }).check();
      await page.getByLabel("Что подтверждено").selectOption(finding);
      await page.getByRole("textbox", { name: "Результат осмотра" }).fill(note);
      await page.getByRole("button", { name: "Отправить", exact: true }).click();
      await expect(log.getByText(note, { exact: true })).toBeVisible();
      return log.locator("article").filter({ hasText: note });
    }

    await upload("Первый ракурс.");
    await page.getByRole("button", { name: "Подтвердить насос" }).click();
    const original = await record("visible_moisture", "Сначала увидел влагу рядом с корпусом.");
    await expect(original.getByText("Текущее наблюдение · кадр №1")).toBeVisible();

    await upload("Связанный ракурс.", true);
    const correction = await record("dry_trace", "Перепроверил, след сухой.");
    await expect(original.getByText("Предыдущее наблюдение · кадр №1")).toBeVisible();
    await expect(correction.getByText("Текущее наблюдение · кадр №2")).toBeVisible();

    const latest = await record("unclear", "На втором ракурсе источник не различим.");
    await page.reload();
    await expect(log.getByText(/Кадр №1 · Фото добавлено/)).toBeVisible();
    await expect(log.getByText(/Кадр №2 · Фото добавлено/)).toBeVisible();
    await expect(original.getByText("Предыдущее наблюдение · кадр №1")).toBeVisible();
    await expect(correction.getByText("Предыдущее наблюдение · кадр №2")).toBeVisible();
    await expect(latest.getByText("Текущее наблюдение · кадр №2")).toBeVisible();
    await expect(latest.getByText("Не удалось определить")).toBeVisible();
    await latest.screenshot({ path: info.outputPath("photo-current-observation.png") });
    await openSource(page, 162);
    await expect(page.getByRole("img", { name: /страница 162/i })).toBeVisible();
    await page.getByRole("button", { name: /Вернуться к диалогу/i }).click();

    await upload("Фото отдельного осмотра.");
    await page.getByRole("button", { name: "Подтвердить насос" }).click();
    const newObservation = await record("unclear", "Результат отдельного осмотра.");
    await expect(newObservation.getByText("Текущее наблюдение · кадр №3")).toBeVisible();
    await expect(latest.getByText("Наблюдение · кадр №2", { exact: true })).toBeVisible();
    await expect(original.getByText("Предыдущее наблюдение · кадр №1")).toBeVisible();
  });

  test("вставляет скриншот в черновик и открывает выбор файла со скрепки", async ({ page, context }) => {
    test.skip(live || manual, "The photo upload branch uses the HTTP fixture");
    await startChat(page);
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const composer = page.getByRole("textbox", { name: "Вопрос механику" });
    const note = "Влажный след на корпусе";
    await page.evaluate(text => navigator.clipboard.writeText(text), note);
    await composer.press("ControlOrMeta+V");
    await expect(composer).toHaveValue(note);

    const clipboardImage = await testImage(page, 320, 240, "image/png");
    await page.evaluate(encoded => {
      const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
      return navigator.clipboard.write([new ClipboardItem({ "image/png": new Blob([bytes], { type: "image/png" }) })]);
    }, clipboardImage.buffer.toString("base64"));
    await composer.press("ControlOrMeta+V");
    await expect(page.getByAltText("Предпросмотр фото")).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Заметка к снимку" })).toHaveValue(note);
    await expect(page.getByRole("button", { name: "Заменить фото" })).toBeVisible();
    await expect(page.getByRole("log").getByText(note, { exact: true })).toHaveCount(0);
    await submitVehiclePhoto(page);
    await expect(page.getByRole("log").getByText(note, { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Подтвердить насос" })).toBeVisible();

    await page.getByRole("button", { name: "Добавить фото", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "Добавить фото" });
    await expect(picker.getByRole("button", { name: "Снять фото" })).toBeVisible();
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      picker.getByRole("button", { name: "Выбрать из галереи" }).click(),
    ]);
    await chooser.setFiles(await testImage(page, 240, 320, "image/jpeg"));
    await expect(page.getByAltText("Предпросмотр фото")).toBeVisible();
    await page.getByRole("button", { name: "Убрать", exact: true }).click();
    await expect(page.getByAltText("Предпросмотр фото")).toHaveCount(0);
    await expect(page.getByRole("textbox", { name: "Вопрос механику" })).toBeFocused();
  });

  test("ручное фото открывает PDF только после подтверждения", async ({ page }, info) => {
    test.skip(!manual || !process.env.PHOTO_E2E_IMAGE, "Set PHOTO_E2E_MODE=manual and PHOTO_E2E_IMAGE");
    await startChat(page);
    const log = page.getByRole("log");
    await page.getByLabel("Файл для фотоосмотра").setInputFiles(process.env.PHOTO_E2E_IMAGE!);
    await page.getByRole("textbox", { name: "Заметка к снимку" }).fill("Кадр насоса для ручной проверки.");
    await submitVehiclePhoto(page);
    await expect(log.getByText("Фото сохранено. Подтвердите, если на снимке водяной насос выбранной машины.")).toBeVisible();
    await expect(log.getByText(/PDF 162|PDF 223/)).toHaveCount(0);
    await page.getByRole("button", { name: "Подтвердить насос" }).click();
    await expect(log.getByText(/PDF 162/)).toBeVisible();
    await page.reload();
    await expect(log.getByText("Кадр насоса для ручной проверки.")).toBeVisible();
    await expect(log.getByText(/PDF 223/)).toHaveCount(0);
    await openSource(page, 162);
    await expect(page.getByRole("img", { name: /страница 162/i })).toBeVisible();
    await page.screenshot({ path: info.outputPath("manual-pdf162.png") });
  });

  test("справочное фото сохраняется отдельно от живого осмотра", async ({ page }, info) => {
    test.skip(manual, "Photo origin is covered in the fixture and live modes");
    test.skip(live && (!process.env.PHOTO_E2E_IMAGE || !process.env.PHOTO_E2E_REFERENCE_IMAGE),
      "Set both real JPEG inputs for live mode");
    test.setTimeout(120_000);
    await startChat(page);
    const input = page.getByLabel("Файл для фотоосмотра");
    const log = page.getByRole("log");
    await input.setInputFiles(live ? process.env.PHOTO_E2E_IMAGE! : await testImage(page, 320, 240, "image/jpeg"));
    await expect(page.getByRole("button", { name: "Отправить на фотоосмотр" })).toBeDisabled();
    await expect(page.getByRole("radio", { name: "С этой машины" })).not.toBeChecked();
    await page.screenshot({ path: info.outputPath("photo-origin-draft.png") });
    await submitVehiclePhoto(page);
    await page.getByRole("button", { name: "Подтвердить насос" }).click({ timeout: 35_000 });
    await expect(log.getByText(/PDF 162/)).toBeVisible();
    await page.getByRole("checkbox", { name: "Результат осмотра" }).check();
    await page.getByLabel("Что подтверждено").selectOption("dry_trace");
    await page.getByRole("textbox", { name: "Результат осмотра" }).fill("Контрольный результат: вижу сухой след.");
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await expect(log.getByText("Контрольный результат: вижу сухой след.")).toBeVisible();

    await input.setInputFiles(live ? process.env.PHOTO_E2E_REFERENCE_IMAGE! : await testImage(page, 240, 320, "image/jpeg"));
    const origin = page.getByRole("radio", { name: "Для сравнения" });
    await origin.check();
    await expect(page.getByRole("checkbox", { name: "Это тот же насос" })).toHaveCount(0);
    await page.getByRole("textbox", { name: "Заметка к снимку" }).fill("Влажный след на другой машине.");
    const response = page.waitForResponse(response => response.url().endsWith("/photo-messages"));
    await page.getByRole("button", { name: "Отправить фото для сравнения" }).click();
    const saved = await response;
    expect(saved.status()).toBe(200);
    const state = await saved.json();
    expect(state.messages.at(-2)).toMatchObject({ photo_reference: true });
    expect(state.messages.at(-2)).not.toHaveProperty("inspection_photo_id");
    await expect(log.getByText(/Кадр №2 · Для сравнения/)).toBeVisible();
    await expect(log.getByText(/Текущее наблюдение · кадр №1/)).toBeVisible();
    await expect(log.getByText(/PDF 223/)).toHaveCount(0);

    await page.reload();
    await expect(log.getByText("Влажный след на другой машине.")).toBeVisible();
    await expect(log.getByText(/Текущее наблюдение · кадр №1/)).toBeVisible();
    await expect(page.getByRole("checkbox", { name: "Результат осмотра" })).toBeVisible();
    await writeFile(info.outputPath("transcript.txt"), await log.innerText());
    await openSource(page, 162);
    await expect(page.getByRole("img", { name: /страница 162/i })).toBeVisible();
    await page.screenshot({ path: info.outputPath("reference-pdf162.png") });
  });

  test("живой Ollama отвечает на загруженный снимок", async ({ page }, info) => {
    test.skip(!live || !process.env.PHOTO_E2E_IMAGE, "Set PHOTO_E2E_MODE=live and PHOTO_E2E_IMAGE");
    test.setTimeout(60_000);
    await startChat(page);
    await ask(page, "Как проверить зазор клапанов?");
    await expect(page.getByRole("log").getByText(/PDF 173/).last()).toBeVisible({ timeout: 15_000 });
    await page.getByLabel("Файл для фотоосмотра").setInputFiles(process.env.PHOTO_E2E_IMAGE!);
    const started = Date.now();
    const response = page.waitForResponse(result => result.url().endsWith("/photo-messages"));
    await submitVehiclePhoto(page);
    const log = page.getByRole("log");
    const status = (await response).status();
    const expectedTimeout = process.env.PHOTO_E2E_EXPECT_TIMEOUT;
    console.log(`Live photo POST: ${status}, ${Date.now() - started} ms`);
    if (expectedTimeout === "auto") expect([200, 503]).toContain(status);
    else expect(status).toBe(expectedTimeout === "1" ? 503 : 200);
    if (status === 503) {
      await expect(page.getByRole("alert")).toContainText("Фотоосмотр сейчас недоступен");
      await expect(page.getByAltText("Предпросмотр фото")).toBeVisible();
      await page.screenshot({ path: info.outputPath("live-deadline.png") });
      await page.getByRole("button", { name: "Убрать", exact: true }).click();
    } else {
      await expect(log.getByText(/На фото может быть водяной насос|Снимок тёмный или смазанный|Снимите ближе|Добавьте общий план|Похоже, на фото другой узел|влажный след не различим/)).toBeVisible();
      await page.screenshot({ path: info.outputPath("live-photo.png") });
    }
    await expect(log.getByText(/PDF 162/)).toHaveCount(0);
    await ask(page, "А на прогретом?");
    await expect(log.getByText(/PDF 173/)).toHaveCount(2, { timeout: 15_000 });
    await writeFile(info.outputPath("transcript.txt"), await log.innerText());
    await info.attach("переписка с живой моделью", { path: info.outputPath("transcript.txt"), contentType: "text/plain; charset=utf-8" });
  });
});
