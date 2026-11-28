export type Profile = "mechanic" | "chief";
export type Status = "normal" | "anomaly" | "check_failed";
export type Quality = "good" | "warning" | "bad";
export type Category = "normal" | "attention" | "quarantine";
export type Urgency = "low" | "medium" | "high";
export type TicketState = "draft" | "queued" | "sending" | "registered" | "rejected" | "review" | "canceled";

export interface Check {
  session_id: string;
  checked_at: string;
  status: Status;
  anomaly_score: number | null;
  confidence: number | null;
  signal_quality: Quality;
  model_version: string;
  model_conflict?: string;
  anomaly_title?: string | null;
  audio_url?: string;
}

export interface Vehicle {
  vehicle_id: string;
  garage_no: string;
  make: string;
  model: string | null;
  display_model: string;
  engine_model: string;
  category: Category;
  reason: string;
  latest: Pick<Check, "session_id" | "checked_at" | "status" | "audio_url"> | null;
  priority?: Urgency | null;
}

export interface FleetSummary {
  counts: Record<Category, number>;
  vehicles: Vehicle[];
}

export interface VehicleHistory {
  vehicle: Vehicle;
  sessions: Check[];
  tickets: Ticket[];
}

export interface Diagnosis extends Omit<Check, "checked_at"> {
  vehicle_id: string;
  anomaly_type: string | null;
  anomaly_title: string | null;
  description: string;
}

export interface Evidence {
  source_id: string;
  manual_id: string;
  manual: string;
  revision: string;
  pdf_page: number;
  engine_scope: string | string[];
  section: string;
  text: string;
  bbox?: number[] | null;
  verified?: boolean;
  fault_code?: string;
  quote?: string;
  quoted_lines?: [number, number];
}

export const evidenceLabel = (source: Evidence) => source.verified === true ? "Подтверждённая цитата" : "Фрагмент для сверки";

export interface Reference {
  source_id?: string;
  manual: string;
  pdf_page: number;
}

export interface Ticket {
  id: string;
  version: number;
  state: TicketState;
  conclusion: string;
  urgency: Urgency;
  operations: string[];
  spare_parts: string[];
  references: Reference[];
  external_id?: string | null;
  anomaly_type: string;
  vehicle_id: string;
  session_id: string;
}

export interface Dialog {
  dialog_id: string;
  version: number;
  vehicle_id: string;
  session_id: string;
  messages: {
    role: "user" | "assistant"; text: string; evidence?: Evidence[]; kind?: string;
    photo_id?: string; inspection_photo_id?: string; photo_stage?: string; photo_result_id?: string; photo_reference?: boolean;
    photo_finding?: InspectionFinding; photo_added_at?: string; photo_audio_checked_at?: string;
    injection_timing_prompt?: boolean;
  }[];
  diagnosis: Diagnosis | null;
  ticket: Ticket | null;
  pending?: boolean;
  photo_pending?: true;
  injection_timing_inspection?: "pending" | "match" | "mismatch";
  photo_inspection?: {
    latest_photo_id: string;
    confirmed_step: { photo_id: string; part: "water_pump"; step: string; source_id: string; pdf_page: number } | null;
    latest_result: { photo_id: string; text: string; finding?: InspectionFinding } | null;
    result_available: boolean;
  };
}

export const inspectionFindings = {
  unclear: "Не удалось определить",
  visible_moisture: "Видна влага, тип или место выхода неизвестны",
  dry_trace: "Виден сухой след",
  coolant_from_drain: "Подтверждена ОЖ из нижнего дренажного отверстия",
} as const;
export type InspectionFinding = keyof typeof inspectionFindings;

export type PhotoDecision = "confirmed" | "rejected";
export type PhotoOrigin = "vehicle" | "reference";
export type PhotoAction =
  | { kind: "upload"; id: string; file: File; caption: string; origin: PhotoOrigin; inspectionPhotoId?: string }
  | { kind: "result"; id: string; resultId: string; text: string; finding: InspectionFinding }
  | { kind: "decision"; id: string; decision: PhotoDecision };

export const categoryLabel: Record<Category, string> = {
  normal: "Норма", attention: "Требует внимания", quarantine: "Карантин",
};
export const outcome: Record<Status, { title: string; next: string; icon: string }> = {
  normal: { title: "По записи отклонений не видно", next: "Продолжайте обычные плановые проверки.", icon: "✓" },
  anomaly: { title: "Звук отличается от обычного", next: "Проверьте предполагаемый узел по инструкции из руководства. Подтверждённые страницы есть в чате.", icon: "!" },
  check_failed: { title: "По записи не удалось оценить двигатель", next: "Повторите запись звука на посту проверки. Когда новая запись появится в списке, выберите её по дате и времени.", icon: "↻" },
};
export const urgencyLabel: Record<Urgency, string> = { low: "Низкая", medium: "Средняя", high: "Высокая" };
export const urgencyRecommendation: Record<Urgency, string> = {
  high: "Рекомендуем дефектовку до рейса.",
  medium: "Рекомендуем дефектовку на ближайшем ТО. До него наблюдайте за признаком.",
  low: "Рекомендуем повторно оценить признак на следующей проверке.",
};
export const ticketStateLabel: Record<TicketState, string> = {
  draft: "Черновик",
  queued: "Ожидает отправки",
  sending: "Отправляется",
  registered: "Зарегистрирована",
  rejected: "Отклонена",
  review: "Регистрация требует сверки",
  canceled: "Отменена",
};
export const qualityLabel: Record<Quality, string> = {
  good: "Двигатель хорошо слышен",
  warning: "Запись с помехами",
  bad: "Запись не подходит для проверки",
};
export const qualityHelp: Record<Quality, string> = {
  good: "Звук можно использовать для проверки.",
  warning: "Из-за постороннего шума оценка менее надёжна.",
  bad: "По этому звуку сделать вывод не получилось.",
};
export const soundScoreHelp = "Чем выше балл, тем более необычным программа считает звук двигателя.";

const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit",
  timeZone: "Europe/Moscow",
});
const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 20, minimumFractionDigits: 2 });
const points = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
export const checkDate = (date: string) => dateFormat.format(new Date(date));
export const scoreLabel = (value: number | null) => value === null ? "—" : decimal.format(value);
export const scorePoints = (value: number) => points.format(value * 100);
export const confidenceMinimum = 0.50;
export function unusableDiagnosis(diagnosis: Pick<Check, "status" | "signal_quality" | "confidence" | "model_conflict">) {
  if (diagnosis.model_conflict) return "Ошибка модели";
  if (diagnosis.status === "check_failed" || diagnosis.signal_quality === "bad") return outcome.check_failed.title;
  if (diagnosis.confidence !== null && diagnosis.confidence < confidenceMinimum) return "Программа не уверена в результате";
  return null;
}
export const dialogPath = (id: string) => "/dialogs/" + encodeURIComponent(id);
export const photoPath = (dialogId: string, id: string) => dialogPath(dialogId) + "/photos/" + encodeURIComponent(id);
export const vehiclePath = (id: string) => "/fleet/" + encodeURIComponent(id);

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function request(profile: Profile, path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  headers.set("X-Demo-Profile", profile);
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch("/api" + path, { ...options, headers });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new Error("Связь с сервисом прервалась. Проверьте подключение и попробуйте ещё раз.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : undefined;
    throw new ApiError(response.status, detail || (response.status === 413
      ? "Выберите фото размером до 5 МБ." : "Не удалось выполнить действие. Попробуйте ещё раз."));
  }
  return response;
}

export async function api<T>(profile: Profile, path: string, options?: RequestInit): Promise<T> {
  return (await request(profile, path, options)).json() as Promise<T>;
}

export const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export function postPhoto(profile: Profile, dialog: Dialog, action: PhotoAction, signal: AbortSignal) {
  if (action.kind === "decision") {
    return api<Dialog>(profile, photoPath(dialog.dialog_id, action.id) + "/confirmation", {
      ...post({ version: dialog.version, decision: action.decision }), signal,
    });
  }
  if (action.kind === "result") {
    return api<Dialog>(profile, photoPath(dialog.dialog_id, action.id) + "/results", {
      ...post({ version: dialog.version, result_id: action.resultId, text: action.text, finding: action.finding }), signal,
    });
  }
  const body = new FormData();
  body.set("version", String(dialog.version));
  body.set("photo_id", action.id);
  body.set("caption", action.caption);
  body.set("origin", action.origin);
  if (action.inspectionPhotoId) body.set("inspection_photo_id", action.inspectionPhotoId);
  body.set("photo", action.file);
  return api<Dialog>(profile, dialogPath(dialog.dialog_id) + "/photo-messages", { method: "POST", body, signal });
}
