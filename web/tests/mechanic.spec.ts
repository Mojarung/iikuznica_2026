import { expect, test, type Page } from "@playwright/test";

const vehicle = {
  vehicle_id: "B418HK98", garage_no: "Г-103", make: "МАЗ", model: "МАЗ-5337",
  display_model: "МАЗ-5337", engine_model: "ЯМЗ-236М2",
  category: "attention", reason: "Аномалия", latest: {
    session_id: "S-0009", checked_at: "2026-11-19T14:50:00+03:00", status: "anomaly",
  },
};
const sessions = [
  { ...vehicle.latest, anomaly_score: 0.9, confidence: 0.81, signal_quality: "warning", model_version: "mock-v1" },
  {
    session_id: "S-0008", checked_at: "2026-11-03T11:00:00+03:00", status: "anomaly",
    anomaly_score: 0.67, confidence: 0.76, signal_quality: "good", model_version: "mock-v1",
  },
];
const evidence = {
  source_id: "source-1", manual_id: "236-re", manual: "236-3902150-Б РЭ",
  revision: "издание 2018", pdf_page: 31, engine_scope: ["ЯМЗ-236М2"],
  section: "Регулировка зазоров", text: "Проверьте зазор на холодном двигателе.",
  bbox: [0.15, 0.21, 0.79, 0.31], verified: true,
};
const id = "dialog-test";
const diagnosis = {
  vehicle_id: vehicle.vehicle_id, ...sessions[0], anomaly_type: "F01", anomaly_title: "Клапанный механизм",
  description: "Слышен металлический стук.",
};
const draft = {
  id: "ticket-1", version: 1, state: "draft", conclusion: "Проверить клапанный механизм",
  urgency: "medium", operations: ["Проверка клапанов"], spare_parts: [],
  references: [{ manual: evidence.manual, pdf_page: evidence.pdf_page }], external_id: null,
  vehicle_id: vehicle.vehicle_id, session_id: vehicle.latest.session_id, anomaly_type: "F01",
};

async function stubService(page: Page, sourceEvidence = evidence,
                           diagnosisResult: typeof diagnosis & { model_conflict?: string } = diagnosis) {
  const diagnosisRequests: unknown[] = [];
  const confirmations: unknown[] = [];
  const patchRequests: unknown[] = [];
  const messages: { role: string, text: string, evidence?: typeof evidence[] }[] = [];
  let hasDiagnosis = false;
  let quarantined = false;
  let ticket: null | (Omit<typeof draft, "external_id"> & { external_id: string | null }) = null;

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    const activeVehicle = quarantined ? { ...vehicle, category: "quarantine", reason: "Проверка линии" } : vehicle;
    const dialog = () => ({
      dialog_id: id, version: messages.length + Number(hasDiagnosis) + 1, vehicle_id: vehicle.vehicle_id,
      session_id: vehicle.latest.session_id, messages, diagnosis: hasDiagnosis ? diagnosisResult : null, ticket,
    });
    const base = "/api/dialogs/" + id;
    if (path === "/api/fleet") return route.fulfill({
      json: { counts: { normal: 25, attention: quarantined ? 24 : 25, quarantine: quarantined ? 1 : 0 }, vehicles: [activeVehicle] },
    });
    if (path === "/api/fleet/" + vehicle.vehicle_id) return route.fulfill({
      json: { vehicle: activeVehicle, sessions, tickets: [] },
    });
    if (path.endsWith("/quarantine")) {
      expect(request.headers()["x-demo-profile"]).toBe("chief");
      quarantined = Boolean(request.postDataJSON().reason);
      return route.fulfill({ json: {} });
    }
    if (path === "/api/dialogs" && request.method() === "GET") return route.fulfill({json:{items:[], has_more:false}});
    if (path === "/api/dialogs") {
      expect(request.postDataJSON()).toEqual({ vehicle_id: vehicle.vehicle_id, session_id: "S-0009" });
      return route.fulfill({ json: dialog() });
    }
    if (path === base + "/diagnose") {
      diagnosisRequests.push(request.postDataJSON());
      hasDiagnosis = true;
      return route.fulfill({ json: dialog() });
    }
    if (path === base + "/messages") {
      messages.push({ role: "user", text: request.postDataJSON().question });
      messages.push({ role: "assistant", text: "Результат поиска в руководстве.", evidence: [sourceEvidence] });
      return route.fulfill({ json: dialog() });
    }
    if (path === base + "/sources/source-1/page") return route.fulfill({
      contentType: "image/png",
      body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+iG5sAAAAASUVORK5CYII=", "base64"),
    });
    if (path === base + "/ticket" && method === "POST") {
      ticket = { ...draft };
      return route.fulfill({ json: dialog() });
    }
    if (path === base + "/ticket" && method === "PATCH") {
      patchRequests.push(request.postDataJSON());
      if (!ticket) return route.fulfill({ status: 404 });
      ticket = { ...ticket, ...request.postDataJSON(), version: ticket.version + 1 };
      return route.fulfill({ json: ticket });
    }
    if (path === base + "/ticket/confirm") {
      confirmations.push(request.postDataJSON());
      if (!ticket) return route.fulfill({ status: 404 });
      ticket = { ...ticket, state: "registered", external_id: "TKT-0027" };
      return route.fulfill({ json: ticket });
    }
    if (path === base + "/ticket") return route.fulfill({ json: ticket });
    if (path === base) return route.fulfill({ json: dialog() });
    await route.fulfill({ status: 404, json: { detail: "unexpected test route " + path } });
  });
  return { diagnosisRequests, confirmations, patchRequests };
}

async function stubVoice(page: Page, supported = true) {
  await page.addInitScript((available) => {
    type Result = { transcript: string }[] & { isFinal: boolean };
    let current: RecognitionStub | undefined;
    let stops = 0;
    let aborts = 0;
    class RecognitionStub {
      lang = "";
      continuous = true;
      interimResults = true;
      onstart?: () => void;
      onend?: () => void;
      onresult?: (event: { resultIndex: number; results: Result[] }) => void;
      onerror?: (event: { error: string }) => void;

      start() {
        current = this;
        this.onstart?.();
      }

      stop() { stops++; }
      abort() { aborts++; }
    }

    Object.defineProperty(window, "SpeechRecognition", { value: undefined, configurable: true });
    Object.defineProperty(window, "webkitSpeechRecognition", {
      value: available ? RecognitionStub : undefined, configurable: true,
    });
    Object.defineProperty(window, "voiceTest", { value: {
      emit: (transcript: string, isFinal: boolean) =>
        current?.onresult?.({ resultIndex: 0, results: [Object.assign([{ transcript }], { isFinal })] }),
      end: () => current?.onend?.(),
      deny: () => current?.onerror?.({ error: "not-allowed" }),
      snapshot: () => ({
        stops, aborts, lang: current?.lang, continuous: current?.continuous, interimResults: current?.interimResults,
      }),
    } });
  }, supported);
}

test("диктует вопрос по-русски в редактируемый черновик", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await stubService(page);
  await stubVoice(page);
  const sent: string[] = [];
  page.on("request", request => {
    if (request.url().endsWith("/messages")) sent.push(request.postDataJSON().question);
  });
  await page.goto("/");
  const question = page.getByRole("textbox", { name: "Вопрос механику" });
  await question.fill("Подскажите,");
  await page.getByRole("button", { name: "Ввести голосом" }).click();
  await expect(page.getByText("Слушаю…", { exact: true })).toBeVisible();
  await page.evaluate(() => Reflect.get(window, "voiceTest").emit("неполный текст", false));
  await expect(question).toHaveValue("Подскажите,");
  await page.getByRole("button", { name: "Остановить диктовку" }).click();
  await expect(page.getByText("Распознаю речь…", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => Reflect.get(window, "voiceTest").snapshot())).toEqual({
    stops: 1, aborts: 0, lang: "ru-RU", continuous: false, interimResults: false,
  });
  await page.evaluate(() => {
    const voiceTest = Reflect.get(window, "voiceTest");
    voiceTest.emit("как проверить зазор?", true);
    voiceTest.end();
  });
  await expect(question).toHaveValue("Подскажите, как проверить зазор?");
  await expect(page.getByRole("button", { name: "Ввести голосом" })).toBeEnabled();
  expect(sent).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await question.fill("Подскажите, как проверить зазор клапанов?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.getByText("Результат поиска в руководстве.")).toBeVisible();
  expect(sent).toEqual(["Подскажите, как проверить зазор клапанов?"]);
});

test("сохраняет черновик при запрете микрофона и отбрасывает результат предыдущей проверки", async ({ page }) => {
  await stubService(page);
  await stubVoice(page);
  await page.goto("/");
  const question = page.getByRole("textbox", { name: "Вопрос механику" });
  const mic = page.getByRole("button", { name: "Ввести голосом" });
  await question.fill("Мой вопрос");
  await mic.click();
  await page.evaluate(() => Reflect.get(window, "voiceTest").deny());
  await expect(page.getByText("Разрешите доступ к микрофону в настройках сайта.")).toBeVisible();
  await expect(question).toHaveValue("Мой вопрос");

  await mic.click();
  const checkButton = page.getByRole("button", { name: /^Дата проверки/ });
  const checkPicker = page.getByRole("dialog", { name: "Выбрать проверку" });
  await checkButton.click();
  await checkPicker.getByRole("button", { name: /S-0008/ }).click();
  await expect(checkPicker).toBeHidden();
  await checkButton.click();
  await expect(checkPicker.getByRole("button", { name: /S-0008/ })).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("Escape");
  await question.fill("Другой вопрос");
  await page.evaluate(() => Reflect.get(window, "voiceTest").emit("старая диктовка", true));
  await expect(question).toHaveValue("Другой вопрос");
  expect(await page.evaluate(() => Reflect.get(window, "voiceTest").snapshot().aborts)).toBe(1);
});

test("в браузере без распознавания речи отправляет обычный текст", async ({ page }) => {
  await stubService(page);
  await stubVoice(page, false);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Ввести голосом" })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Вопрос механику" }).fill("Как проверить зазор?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.getByText("Результат поиска в руководстве.")).toBeVisible();
});

test("на телефоне находит машину и выбирает нужную запись", async ({ page }) => {
  await stubService(page);
  const second = {
    ...vehicle, vehicle_id: "A200BC98", garage_no: "Г-204",
    make: "Урал", model: "Урал-4320", display_model: "Урал-4320", engine_model: "ЯМЗ-536",
    latest: { ...vehicle.latest, session_id: "S-0010" },
  };
  const older = { ...sessions[1], session_id: "S-0007" };
  await page.route("**/api/fleet", route => route.fulfill({
    json: { counts: { normal: 0, attention: 2, quarantine: 0 }, vehicles: [vehicle, second] },
  }));
  await page.route("**/api/fleet/" + second.vehicle_id, route => route.fulfill({
    json: { vehicle: second, sessions: [older, { ...sessions[0], ...second.latest }], tickets: [] },
  }));
  await page.route("**/api/dialogs", route => route.request().method() === "POST" ? route.fulfill({
    json: { dialog_id: id, version: 1, ...route.request().postDataJSON(), messages: [], diagnosis: null, ticket: null },
  }) : route.fallback());

  await page.goto("/");
  const picker = page.getByRole("dialog", { name: "Выбрать машину" });
  await page.getByRole("button", { name: /Сменить машину: B418HK98/ }).click();
  await expect(picker.getByRole("button", { name: /B418HK98/ })).toHaveAttribute("aria-current", "true");
  await expect(picker).toHaveCSS("width", "360px");
  const search = picker.getByRole("searchbox", { name: "Поиск машины" });
  await search.fill("не найдено");
  await expect(picker.getByRole("status")).toHaveText("Машины не найдены");
  await search.fill("г 204");
  await expect(picker.getByRole("listitem")).toHaveCount(1);
  await picker.getByRole("button", { name: /A200BC98.*ЯМЗ-536/ }).click();
  await expect(picker).toBeHidden();
  await expect(page.getByRole("button", { name: /Сменить машину: A200BC98/ })).toBeFocused();

  await page.getByRole("button", { name: /^Дата проверки/ }).click();
  const checkPicker = page.getByRole("dialog", { name: "Выбрать проверку" });
  await expect(checkPicker.getByRole("button", { name: /S-0010/ })).toHaveAttribute("aria-current", "true");
  await checkPicker.getByRole("button", { name: /S-0007/ }).click();
  await expect(checkPicker).toBeHidden();
  const created = page.waitForRequest(request => request.method() === "POST" && request.url().endsWith("/api/dialogs"));
  await page.getByRole("button", { name: "Проверить звук двигателя" }).click();
  expect((await created).postDataJSON()).toEqual({ vehicle_id: second.vehicle_id, session_id: older.session_id });
});

test("на телефоне открывает основание и возвращается к тому же диалогу", async ({ page }) => {
  const service = await stubService(page);
  await page.goto("/");
  await expect(page.getByText("ЯМЗ-236М2").first()).toBeVisible();
  await page.getByRole("button", { name: "Проверить звук двигателя" }).click();
  await expect(page.getByRole("heading", { name: "Обнаружена аномалия" })).toBeVisible();
  await expect(page.getByText(/⚠ Запись с помехами/)).toBeVisible();
  expect(service.diagnosisRequests).toEqual([{ version: 1 }]);
  const question = page.getByRole("textbox", { name: "Вопрос механику" });
  await question.fill("Как проверить зазор?");
  await question.press("Enter");
  const source = page.getByRole("button", { name: /236-3902150-Б РЭ.*31/ });
  await source.scrollIntoViewIfNeeded();
  await expect(source.locator(".source-preview img")).toHaveAttribute("src", /^blob:/);
  await source.click();
  await expect(page.getByRole("heading", { name: "236-3902150-Б РЭ" })).toBeVisible();
  await expect(page.getByRole("img", { name: /страница 31/i })).toBeVisible();
  await page.getByRole("button", { name: "Увеличить страницу" }).click();
  await expect(page.getByText("125%")).toBeVisible();
  await page.getByRole("button", { name: "Вернуться к диалогу" }).click();
  await expect(page.getByText("Как проверить зазор?")).toBeVisible();
  await expect(source).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
});

test("отправляет только сохранённую версию после отдельного подтверждения", async ({ page }) => {
  const service = await stubService(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Проверить звук двигателя" }).click();
  await page.getByRole("button", { name: "Создать заявку" }).click();
  await page.getByRole("textbox", { name: "Заключение" }).fill("Осмотреть клапанный механизм");
  const priority = page.getByRole("combobox", { name: "Срочность дефектовки" });
  await priority.selectOption("high");
  await expect(page.getByText("Рекомендуем дефектовку до рейса.")).toBeVisible();
  await priority.selectOption("low");
  await expect(page.getByText("Рекомендуем повторно оценить признак на следующей проверке.")).toBeVisible();
  await priority.selectOption("medium");
  const warning = page.getByRole("checkbox", { name: /учёл предупреждение/ });
  await warning.check();
  await expect(page.getByRole("button", { name: "Подтвердить отправку" })).toBeDisabled();
  await page.getByRole("button", { name: "Сохранить изменения" }).click();
  await expect(warning).not.toBeChecked();
  await expect(page.getByRole("button", { name: "Подтвердить отправку" })).toBeDisabled();
  await warning.check();
  await expect(page.getByRole("button", { name: "Подтвердить отправку" })).toBeEnabled();
  expect(service.confirmations).toEqual([]);
  expect(service.patchRequests).toEqual([{
    version: 1, conclusion: "Осмотреть клапанный механизм", urgency: "medium",
    operations: ["Проверка клапанов"], spare_parts: [],
  }]);
  await page.getByRole("button", { name: "Подтвердить отправку" }).click();
  await expect(page.getByText("TKT-0027")).toBeVisible();
  expect(service.confirmations).toEqual([{ version: 2, dialog_version: 2, warning_acknowledged: true }]);
  await page.reload();
  await expect(page.getByText("TKT-0027")).toBeVisible();
  expect(service.confirmations).toHaveLength(1);
});

test("при низкой уверенности показывает порог и предупреждение, скрывая гипотезу и заявку", async ({ page }) => {
  await stubService(page, evidence, { ...diagnosis, confidence: 0.49 });
  await page.goto("/");
  await page.getByRole("button", { name: "Проверить звук двигателя" }).click();
  await expect(page.getByRole("heading", { name: "Уверенность ниже порога" })).toBeVisible();
  await expect(page.getByText(/Минимальная уверенность для вывода — 0,50/)).toBeVisible();
  await expect(page.getByText(/⚠ Запись с помехами/)).toBeVisible();
  await expect(page.getByText(/Инженерная гипотеза/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Создать заявку" })).toHaveCount(0);
});

test("показывает ошибку модели вместо аномалии и скрывает создание заявки", async ({ page }) => {
  await stubService(page, evidence, {
    ...diagnosis, anomaly_type: "F08", anomaly_title: "Дизельная топливоподача",
    model_conflict: "ЗМЗ-5234.10 · бензин. Сигнал F08 относится к дизелю. Повторите проверку.",
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Проверить звук двигателя" }).click();
  await expect(page.getByRole("heading", { name: "Ошибка модели", exact: true })).toBeVisible();
  await expect(page.getByText(/5234\.10.*F08.*Повторите проверку/)).toBeVisible();
  await expect(page.getByText(/Инженерная гипотеза|Обнаружена аномалия/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Создать заявку" })).toHaveCount(0);
});

test("главный механик видит изменение сводки и историю из очереди", async ({ page }) => {
  await stubService(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Сменить роль" }).click();
  await page.getByRole("button", { name: "Главный механик" }).click();
  await page.getByRole("button", { name: "Парк" }).click();
  await page.getByRole("button", { name: /B418HK98/ }).click();
  await expect(page.getByRole("heading", { name: "История проверок" })).toBeVisible();
  await expect(page.getByRole("button", { name: "S-0008" })).toBeVisible();
  await page.getByRole("textbox", { name: "Причина карантина" }).fill("Проверка линии");
  await page.getByRole("button", { name: "Поместить в карантин" }).click();
  await page.getByRole("button", { name: "Подтвердить карантин" }).click();
  await expect(page.getByText("Карантин", { exact: true }).first()).toBeVisible();
  await page.getByRole("checkbox", { name: "Норма", exact: true }).uncheck();
  await expect(page.getByRole("button", { name: /B418HK98/ })).toContainText("Карантин");
});

test("непроверенный фрагмент явно обозначен в диалоге и на странице руководства", async ({ page }) => {
  await stubService(page, { ...evidence, verified: false });
  await page.goto("/");
  const question = page.getByRole("textbox", { name: "Вопрос механику" });
  await question.fill("Где описана регулировка зазоров?");
  await question.press("Enter");
  const candidate = page.getByRole("button", { name: /Фрагмент для сверки.*PDF 31/ });
  await expect(candidate).toBeVisible();
  await expect(candidate.locator(".source-preview")).toHaveCount(0);
  await candidate.click();
  await expect(page.getByRole("heading", { name: "Фрагмент для сверки" })).toBeVisible();
});

const anotherVehicle = {
  ...vehicle, vehicle_id: "P456AT178", garage_no: "Г-101", model: "МАЗ-5337", engine_model: "ЯМЗ-536",
  latest: { session_id: "S-0003", checked_at: "2026-11-19T13:30:00+03:00", status: "check_failed" },
  reason: "Повторить запись",
};
const anotherSession = {
  ...anotherVehicle.latest, anomaly_score: null, confidence: null, signal_quality: "bad", model_version: "mock-v1",
};

type DelayedRequest = "restore" | "create" | "diagnose";

async function stubContextSwitch(page: Page, delayed: DelayedRequest) {
  let enter = () => {};
  let release = () => {};
  let finish = () => {};
  const waiting = new Promise<void>((resolve) => { enter = resolve; });
  const postpone = new Promise<void>((resolve) => { release = resolve; });
  const completed = new Promise<void>((resolve) => { finish = resolve; });
  const hold = async (respond: () => Promise<void>) => {
    enter();
    await postpone;
    try { await respond(); }
    finally { finish(); }
  };
  const previous = {
    dialog_id: id, version: 1, vehicle_id: vehicle.vehicle_id, session_id: "S-0009",
    messages: [], diagnosis: null, ticket: null,
  };
  const previousResult = {
    ...previous, version: 2, diagnosis, ticket: draft,
    messages: [{ role: "assistant", text: "Ответ для прежней машины.", evidence: [evidence] }],
  };
  const current = {
    dialog_id: "dialog-next", version: 1, vehicle_id: anotherVehicle.vehicle_id, session_id: "S-0003",
    messages: [], diagnosis: null, ticket: null,
  };
  let currentResult = current as typeof current & { diagnosis: typeof anotherSession | null };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/fleet") return route.fulfill({
      json: { counts: { normal: 0, attention: 2, quarantine: 0 }, vehicles: [vehicle, anotherVehicle] },
    });
    if (path === "/api/fleet/" + vehicle.vehicle_id) return route.fulfill({ json: { vehicle, sessions, tickets: [] } });
    if (path === "/api/fleet/" + anotherVehicle.vehicle_id) return route.fulfill({
      json: { vehicle: anotherVehicle, sessions: [anotherSession], tickets: [] },
    });
    if (path === "/api/dialogs" && request.method() === "GET") return route.fulfill({json:{items:[], has_more:false}});
    if (path === "/api/dialogs") {
      if (request.postDataJSON().vehicle_id === vehicle.vehicle_id) {
        if (delayed === "create") return hold(() => route.fulfill({ json: previous }));
        return route.fulfill({ json: previous });
      }
      expect(request.postDataJSON()).toEqual({ vehicle_id: anotherVehicle.vehicle_id, session_id: "S-0003" });
      return route.fulfill({ json: current });
    }
    if (path === "/api/dialogs/" + id) {
      if (delayed === "restore") return hold(() => route.fulfill({ json: previousResult }));
      return route.fulfill({ json: previousResult });
    }
    if (path === "/api/dialogs/" + id + "/diagnose") {
      if (delayed === "diagnose") return hold(() => route.fulfill({ json: previousResult }));
      return route.fulfill({ json: previousResult });
    }
    if (path === "/api/dialogs/dialog-next/diagnose") {
      currentResult = {
        ...current, version: 2,
        diagnosis: {
          ...anotherSession, vehicle_id: anotherVehicle.vehicle_id, anomaly_type: null, anomaly_title: null,
          description: "Запись отбракована",
        },
      } as typeof currentResult;
      return route.fulfill({ json: currentResult });
    }
    if (path === "/api/dialogs/dialog-next") return route.fulfill({ json: currentResult });
    return route.fulfill({ status: 404, json: { detail: "unexpected test request" } });
  });
  return { waiting, release, completed };
}

for (const delayed of ["restore", "create", "diagnose"] as const) {
  test(`выбор из парка не пропускает ответ предыдущей машины (${delayed})`, async ({ page }) => {
    const pending = await stubContextSwitch(page, delayed);
    if (delayed === "restore") await page.addInitScript((dialogId) => {
      if (sessionStorage.getItem("test-initialized")) return;
      sessionStorage.setItem("test-initialized", "1");
      sessionStorage.setItem("mechanic-dialog:mechanic", dialogId);
    }, id);
    await page.goto(delayed === "restore" ? "/#source=source-1" : "/");
    const action = page.getByRole("button", { name: "Проверить звук двигателя" });
    try {
      if (delayed !== "restore") await action.click();
      await pending.waiting;
      await page.getByRole("button", { name: "Парк" }).click();
      await page.getByRole("button", { name: /P456AT178/ }).click();
      await page.getByRole("button", { name: "Открыть последнюю проверку" }).click();
      await expect(page.getByRole("button", { name: "Сменить машину: P456AT178" })).toBeVisible();
      await expect(action).toBeEnabled({ timeout: 1200 });
      await action.click();
      await expect(page.getByRole("heading", { name: "Запись непригодна" })).toBeVisible();
    } finally {
      pending.release();
    }
    await pending.completed;
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expect(page.getByRole("heading", { name: "Запись непригодна" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Заявка на дефектовку" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /236-3902150-Б/ })).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("heading", { name: "Запись непригодна" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Сменить машину: P456AT178" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Заявка на дефектовку" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /236-3902150-Б/ })).toHaveCount(0);
    await expect(page).not.toHaveURL(/#source=/);
  });
}
