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
  latest: Pick<Check, "session_id" | "checked_at" | "status">;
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
  quote?: string;
  quoted_lines?: [number, number];
}

export const evidenceLabel = (source: Evidence) => source.verified === true ? "Основание" : "Фрагмент для сверки";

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
  messages: { role: "user" | "assistant"; text: string; evidence?: Evidence[]; kind?: string }[];
  diagnosis: Diagnosis | null;
  ticket: Ticket | null;
  pending?: boolean;
}

export const categoryLabel: Record<Category, string> = {
  normal: "Норма", attention: "Требует внимания", quarantine: "Карантин",
};
export const outcome: Record<Status, { title: string; next: string; icon: string }> = {
  normal: { title: "Норма", next: "Продолжить эксплуатацию в рамках штатных проверок.", icon: "✓" },
  anomaly: { title: "Обнаружена аномалия", next: "Сверить признаки с руководством и подготовить дефектовку.", icon: "!" },
  check_failed: { title: "Запись непригодна", next: "Повторить запись и выбрать новую проверку.", icon: "↻" },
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
  good: "Годная запись",
  warning: "Запись с помехами",
  bad: "Непригодная запись",
};

const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit",
  timeZone: "Europe/Moscow",
});
const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
export const checkDate = (date: string) => dateFormat.format(new Date(date));
export const scoreLabel = (value: number | null) => value === null ? "—" : decimal.format(value);
export const confidenceMinimum = 0.50;
export function unusableDiagnosis(diagnosis: Diagnosis) {
  if (diagnosis.model_conflict) return "Ошибка модели";
  if (diagnosis.status === "check_failed" || diagnosis.signal_quality === "bad") return "Запись непригодна";
  if (diagnosis.confidence !== null && diagnosis.confidence < confidenceMinimum) return "Уверенность ниже порога";
  return null;
}
export const dialogPath = (id: string) => "/dialogs/" + encodeURIComponent(id);
export const vehiclePath = (id: string) => "/fleet/" + encodeURIComponent(id);

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function request(profile: Profile, path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  headers.set("X-Demo-Profile", profile);
  if (options.body) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch("/api" + path, { ...options, headers });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new Error("Связь со стендом прервалась. Повторите запрос.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : undefined;
    throw new ApiError(response.status, detail || "Стенд не выполнил запрос. Повторите попытку.");
  }
  return response;
}

export async function api<T>(profile: Profile, path: string, options?: RequestInit): Promise<T> {
  return (await request(profile, path, options)).json() as Promise<T>;
}

export const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
