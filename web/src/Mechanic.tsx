import { ChatHistory } from "./ChatHistory";
import { Icon } from "./Icon";
import { lazy, Suspense, type ClipboardEvent, type FormEvent, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  api, ApiError, type Check, type Diagnosis, type Dialog, dialogPath, type Evidence, evidenceLabel,
  confidenceMinimum, type InspectionFinding, inspectionFindings, outcome, post, postPhoto, type PhotoAction, type PhotoOrigin, type Profile, qualityHelp, qualityLabel, scoreLabel, scorePoints, soundScoreHelp, ticketStateLabel, unusableDiagnosis,
  type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";
import { SourcePage } from "./SourcePage";
import { SourcePreview } from "./SourcePreview";
import { CheckPicker, VehiclePicker } from "./MachinePicker";
import { ChatTurn, ChatWait } from "./ChatTurn";
import { ChatRecording } from "./ChatRecording";
import { ChatPhoto } from "./ChatPhoto";
import { useVoiceInput } from "./useVoiceInput";
import { ArrowDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { Dialog as PhotoPickerDialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import "./chat.css";

const TicketPreview = lazy(() => import("./TicketPreview").then(module => ({ default: module.TicketPreview })));

type TurnAction = "diagnose" | "messages" | "ticket" | "photo";

type CheckSelection = { vehicleId: string; sessionId: string };
type Selection = CheckSelection & { nonce: number };

const checkStatus = { normal: "В норме", anomaly: "Отклонение", check_failed: "Повторить запись" };

function readQuestionDraft(profile: Profile, vehicleId: string, sessionId: string) {
  const key = `mechanic-question:${profile}:${vehicleId}:${sessionId}`;
  let text = "";
  try { text = sessionStorage.getItem(key) ?? ""; } catch { /* Keep typing available without browser storage. */ }
  return { key, text };
}

function nextCheckStep(dialog: Dialog, engine?: string) {
  const { diagnosis, messages } = dialog;
  if (!diagnosis || diagnosis.model_conflict) return "";
  if (unusableDiagnosis(diagnosis)) return outcome.check_failed.next;
  if (diagnosis.status !== "anomaly") return outcome[diagnosis.status].next;
  if (dialog.injection_timing_inspection === "pending") return "Зафиксируйте результат проверки меток в диалоге.";
  if (dialog.injection_timing_inspection === "mismatch" && dialog.ticket) {
    return "Откройте заявку на регулировку по результатам осмотра.";
  }
  if (dialog.ticket && dialog.ticket.state !== "canceled") return "";
  if (dialog.pending && !dialog.photo_pending) return "Ищем подтверждённые операции в руководствах.";

  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index];
    if (message.kind === "verdict") break;
    if (message.kind === "photo") continue;
    const hasOperation = message.evidence?.some(entry => entry.verified === true && entry.fault_code === diagnosis.anomaly_type &&
      engine && (Array.isArray(entry.engine_scope) ? entry.engine_scope.includes(engine) : entry.engine_scope === engine));
    if (hasOperation) return outcome.anomaly.next;
  }
  return "Передайте ответственному механику запись и описание признака для очной дефектовки.";
}

function RecordingQuality({ quality }: { quality: Check["signal_quality"] }) {
  return <div><dt>Качество записи</dt><dd><strong>{qualityLabel[quality]}</strong>
    <p>{qualityHelp[quality]}</p></dd></div>;
}

function Verdict({ diagnosis, next, actions }: { diagnosis: Diagnosis; next: string; actions?: ReactNode }) {
  const copy = outcome[diagnosis.model_conflict ? "check_failed" : diagnosis.status];
  const unusable = unusableDiagnosis(diagnosis);
  const weakConfidence = !diagnosis.model_conflict && diagnosis.status !== "check_failed" && diagnosis.signal_quality !== "bad"
    && diagnosis.confidence !== null && diagnosis.confidence < confidenceMinimum;
  const soundScore = !unusable && diagnosis.anomaly_score !== null ? scorePoints(diagnosis.anomaly_score) : null;
  const showConfidence = !unusable && diagnosis.status === "anomaly";
  const confidence = diagnosis.confidence === null ? null : scorePoints(diagnosis.confidence);
  const showQuality = !diagnosis.model_conflict && diagnosis.signal_quality !== "warning";
  return <article className="garage-result" data-tone={unusable ? "danger" : diagnosis.status === "normal" ? "success" : "warning"}>
    <div className="garage-result-main">
      <div>
        <p className="verdict-recording">Запись {diagnosis.session_id}</p>
        <h2 id="check-result-title" tabIndex={-1}>{unusable ?? copy.title}</h2>
        {!unusable && diagnosis.anomaly_title && <strong>Что проверить — {diagnosis.anomaly_title}</strong>}
        {diagnosis.model_conflict ? <p>{diagnosis.model_conflict}</p> : weakConfidence
          ? <p>Уверенность ниже {scorePoints(confidenceMinimum)} баллов из 100. Для вывода нужна другая запись.</p>
          : !unusable && <p>{diagnosis.description}</p>}
        {!unusable && diagnosis.anomaly_title && <p className="muted check-note">Предположение по звуку. Причину уточнит механик при осмотре.</p>}
        {diagnosis.signal_quality === "warning" && <p className="garage-caution">Запись с помехами. {qualityHelp.warning}</p>}
      </div>
    </div>
    {next && <div className="garage-next"><strong>Что делать дальше</strong><p>{next}</p></div>}
    {actions && <div className="verdict-actions">{actions}</div>}
    {(showQuality || soundScore !== null || showConfidence) && <dl className="check-explanation">
      {showQuality && <RecordingQuality quality={diagnosis.signal_quality}/>}
      {soundScore !== null && <div><dt>Отклонение звука</dt>
        <dd><strong>{soundScore} из 100 баллов</strong>
          <p>{soundScoreHelp} По этому баллу нельзя определить износ или вероятность поломки.</p></dd></div>}
      {showConfidence && <div><dt>Уверенность программы</dt>
        <dd>{confidence === null ? <strong>Программа не передала оценку</strong> : <>
          <strong>{confidence} из 100 баллов</strong>
          <p>Насколько программа уверена в оценке записи. Для вывода нужно хотя бы {scorePoints(confidenceMinimum)} баллов.</p>
        </>}</dd></div>}
    </dl>}
    <Collapsible className="garage-telemetry">
      <CollapsibleTrigger render={<Button variant="ghost" className="metrics-toggle" />}>
        Технические данные проверки <Icon name="down"/>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <dl>
        <div><dt>Отклонение звука (от 0 до 1)</dt><dd>{scoreLabel(diagnosis.anomaly_score)}</dd></div>
        <div><dt>Уверенность программы (от 0 до 1)</dt><dd>{scoreLabel(diagnosis.confidence)}</dd></div>
        <div><dt>Версия модели</dt><dd>{diagnosis.model_version}</dd></div>
        <div><dt>Источник результата</dt><dd>Mock ML · {diagnosis.session_id}</dd></div>
        {!unusable && diagnosis.anomaly_type && <div><dt>Код сигнала</dt><dd>{diagnosis.anomaly_type}</dd></div>}
        </dl>
      </CollapsibleContent>
    </Collapsible>
  </article>;
}

function sourceFromLocation() {
  const params = new URLSearchParams(window.location.hash.slice(1));
  return { sourceId: params.get("source"), dialogId: params.get("dialog") };
}

function clearSourceLocation() {
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  return sourceFromLocation();
}

export function Mechanic({ profile, vehicles, active, selection }: {
  profile: Profile;
  vehicles: Vehicle[];
  active: boolean;
  selection?: Selection;
}) {
  const storageKey = "mechanic-dialog:" + profile;
  const [dialog, setDialog] = useState<Dialog>();
  const [vehicleId, setVehicleId] = useState(vehicles[0]?.vehicle_id ?? "");
  const [sessionId, setSessionId] = useState(vehicles[0]?.latest?.session_id ?? "");
  const [sessions, setSessions] = useState<Check[]>([]);
  const [draft, setDraft] = useState(() => readQuestionDraft(profile, vehicleId, sessionId));
  const question = draft.text;
  function setQuestion(value: string | ((previous: string) => string)) {
    setDraft(current => ({ ...current, text: typeof value === "function" ? value(current.text) : value }));
  }
  const [outgoing, setOutgoing] = useState<{ text: string; first: boolean }>();
  const [photoEnabled, setPhotoEnabled] = useState(false);
  const [attachment, setAttachment] = useState<{ file: File; id: string; origin?: PhotoOrigin }>();
  const [previewUrl, setPreviewUrl] = useState("");
  const [resultMode, setResultMode] = useState(false);
  const [finding, setFinding] = useState<InspectionFinding>("unclear");
  const [linkNewFrame, setLinkNewFrame] = useState(false);
  const [photoError, setPhotoError] = useState("");
  const [photoStatus, setPhotoStatus] = useState("");
  const [reconciling, setReconciling] = useState<{ dialogId: string; action: PhotoAction }>();
  const [photoRetry, setPhotoRetry] = useState<PhotoAction>();
  const photoInput = useRef<HTMLInputElement>(null);
  const cameraInput = useRef<HTMLInputElement>(null);
  const [photoPickerOpen, setPhotoPickerOpen] = useState(false);
  const [discardPhoto, setDiscardPhoto] = useState<() => void>();
  const [ticketOpen, setTicketOpen] = useState(false);
  const [resultOpen, setResultOpen] = useState(false);
  const [awayFromLatest, setAwayFromLatest] = useState(false);
  const photoTrigger = useRef<HTMLButtonElement>(null);
  const ticketTrigger = useRef<HTMLButtonElement>(null);
  const resultTrigger = useRef<HTMLButtonElement>(null);
  const scrollBeforeSource = useRef({ thread: 0, page: 0 });
  const logPane = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const workspaceTitle = useRef<HTMLHeadingElement>(null);
  const follow = useRef(true);
  const previousThread = useRef({ id: "", count: 0 });
  const animatedFirstDialog = useRef<string | null>(null);
  const firstNewMessage = previousThread.current.id === dialog?.dialog_id ? previousThread.current.count : Infinity;
  useEffect(() => {
    if (attachment || resultMode) return;
    try {
      if (draft.text) sessionStorage.setItem(draft.key, draft.text);
      else sessionStorage.removeItem(draft.key);
    } catch { /* The in-memory draft remains available. */ }
  }, [attachment, draft, resultMode]);
  useLayoutEffect(() => {
    const pane = logPane.current;
    if (pane && follow.current) {
      const hasConversation = Boolean(dialog?.messages.length || dialog?.pending || outgoing);
      pane.scrollTop = hasConversation ? pane.scrollHeight : 0;
    }
    previousThread.current = { id: dialog?.dialog_id ?? "", count: dialog?.messages.length ?? 0 };
  }, [dialog?.dialog_id, dialog?.messages.length, dialog?.pending, outgoing, resultOpen]);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!active || !viewport) return;
    let frame = 0;
    const keepComposerVisible = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const input = composer.current;
        const form = input?.form;
        if (!input || document.activeElement !== input || !form || viewport.scale !== 1) return;
        const area = form.getBoundingClientRect();
        const bottom = area.height > viewport.height ? input.getBoundingClientRect().bottom : area.bottom;
        const overflow = bottom - viewport.offsetTop - viewport.height;
        if (overflow > 0) window.scrollBy({ top: overflow + 8, behavior: "instant" });
      });
    };
    viewport.addEventListener("resize", keepComposerVisible);
    return () => {
      viewport.removeEventListener("resize", keepComposerVisible);
      cancelAnimationFrame(frame);
    };
  }, [active]);

  const [error, setError] = useState("");
  const [diagnosisError, setDiagnosisError] = useState("");
  const [working, setWorking] = useState<TurnAction>();
  const busy = Boolean(working);
  const [restoring, setRestoring] = useState(!selection && Boolean(sessionStorage.getItem(storageKey)));
  const [linkedSource, setLinkedSource] = useState(sourceFromLocation);
  const turnRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const pendingRequest = useRef<AbortController | null>(null);
  const openingSource = useRef<HTMLButtonElement | null>(null);
  const previousSelection = useRef<number | undefined>(undefined);
  const photoConfirmationHintId = useId();
  const context = vehicles.find((vehicle) => vehicle.vehicle_id === vehicleId);
  const canAttach = photoEnabled && context?.engine_model === "ЯМЗ-536" && Boolean(sessionId);
  const photoIds = dialog?.messages.flatMap(message =>
    message.photo_added_at && message.photo_id ? [message.photo_id] : []) ?? [];
  const lastPhoto = dialog?.messages.filter(message => message.photo_added_at && !message.photo_reference).at(-1)?.photo_id;
  const photoNumbers = new Map(photoIds.map((id, index) => [id, index + 1]));
  const inspection = dialog?.photo_inspection;
  const activeInspectionId = inspection?.result_available ? inspection.confirmed_step?.photo_id : undefined;
  const seenInspectionResults = new Set<string>();
  const photoResultLabels = new Map<string, string>();
  for (const message of (dialog?.messages ?? []).slice().reverse()) {
    if (!message.photo_result_id) continue;
    const inspectionId = message.inspection_photo_id ?? message.photo_id;
    let label = "Наблюдение";
    if (inspectionId) {
      if (seenInspectionResults.has(inspectionId)) label = "Предыдущее наблюдение";
      else if (inspectionId === activeInspectionId) label = "Текущее наблюдение";
      seenInspectionResults.add(inspectionId);
    }
    const frameNumber = message.photo_id ? photoNumbers.get(message.photo_id) : undefined;
    photoResultLabels.set(message.photo_result_id, frameNumber === undefined ? label : `${label} · кадр №${frameNumber}`);
  }
  const resultAvailable = canAttach && Boolean(inspection?.result_available);
  const activeResultMode = resultMode && resultAvailable && !attachment;
  const sendLabel = attachment?.origin === "reference" ? "Отправить фото для сравнения"
    : attachment ? "Отправить на фотоосмотр" : "Отправить";
  const photoDecision = dialog?.messages.filter(
    message => message.photo_id === lastPhoto && ["confirmed", "rejected"].includes(message.photo_stage ?? ""),
  ).at(-1)?.photo_stage;
  const evidence = dialog?.messages.flatMap((message) => message.evidence ?? []) ?? [];
  const source = linkedSource.dialogId === dialog?.dialog_id
    ? evidence.find((item) => item.source_id === linkedSource.sourceId)
    : undefined;
  const locked = restoring || busy || Boolean(reconciling);
  const canDictate = active && Boolean(sessionId) && !locked && !dialog?.pending && !source && !attachment && !activeResultMode;
  const voice = useVoiceInput(JSON.stringify([profile, vehicleId, sessionId, dialog?.dialog_id]), canDictate, text => {
    setQuestion(draft => (draft + (draft && !/\s$/.test(draft) ? " " : "") + text).slice(0, 1500));
  });
  const voiceActive = voice.phase !== "idle";
  const voiceStatus = voice.error || ({
    idle: "", starting: "Запрашиваю микрофон…", listening: "Слушаю…", stopping: "Распознаю речь…",
  }[voice.phase]);

  function restore(id: string) {
    voice.cancel();
    setRestoring(true);
    const controller = new AbortController();
    turnRequest.current = controller;
    api<Dialog>(profile, dialogPath(id), { signal: controller.signal })
      .then((saved) => {
        if (controller.signal.aborted) return;
        sessionStorage.setItem(storageKey, saved.dialog_id);
        setDialog(saved);
        if (saved.vehicle_id !== vehicleId) {
          historyRequest.current?.abort();
          setSessions([]);
        }
        setVehicleId(saved.vehicle_id);
        setSessionId(saved.session_id);
        setDraft(readQuestionDraft(profile, saved.vehicle_id, saved.session_id));
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        if (failure instanceof ApiError && [403, 404].includes(failure.status)) {
          sessionStorage.removeItem(storageKey);
        } else {
          setError(failure.message);
        }
      })
      .finally(() => {
        if (turnRequest.current !== controller) return;
        turnRequest.current = null;
        setRestoring(false);
      });
  }
  useEffect(() => {
    const id = sessionStorage.getItem(storageKey);
    if (id && !selection) restore(id);
    return () => {
      turnRequest.current?.abort();
      turnRequest.current = null;
    };
  }, [profile, storageKey]); // Restore only on entry. Fleet selection starts a new context.

  useEffect(() => {
    const controller = new AbortController();
    api<{ enabled: boolean }>(profile, "/dialogs/photo-capability", { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setPhotoEnabled(value.enabled); })
      .catch(() => { if (!controller.signal.aborted) setPhotoEnabled(false); });
    return () => controller.abort();
  }, [profile]);

  const previewFile = attachment?.file;
  useEffect(() => {
    if (!previewFile) {
      setPreviewUrl("");
      return;
    }
    const url = URL.createObjectURL(previewFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [previewFile]);

  useLayoutEffect(() => {
    if (!selection || selection.nonce === previousSelection.current) return;
    previousSelection.current = selection.nonce;
    const sameCheck = vehicleId === selection.vehicleId && sessionId === selection.sessionId;
    if (sameCheck && dialog) {
      openingSource.current = null;
      setTicketOpen(false);
      if (sourceFromLocation().sourceId) setLinkedSource(clearSourceLocation());
      setResultOpen(true);
      if (!dialog.diagnosis) void act("diagnose");
    } else if (!(sameCheck && working === "diagnose")) {
      beforeContextChange(() => {
        choose(selection.vehicleId, selection.sessionId);
        setResultOpen(true);
        void act("diagnose", { selection });
      });
    }
    const frame = requestAnimationFrame(() => workspaceTitle.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [selection]);

  useEffect(() => {
    if (!vehicleId) return;
    const controller = new AbortController();
    historyRequest.current = controller;
    api<VehicleHistory>(profile, vehiclePath(vehicleId), { signal: controller.signal })
      .then((history) => {
        if (controller.signal.aborted) return;
        setSessions(history.sessions.slice().sort((a, b) => Date.parse(b.checked_at) - Date.parse(a.checked_at)));
      })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [profile, vehicleId]);

  const pendingId = reconciling?.dialogId ?? (dialog?.pending ? dialog.dialog_id : undefined);
  const photoPending = dialog?.photo_pending;
  useEffect(() => {
    if (!pendingId) return;
    const controller = new AbortController();
    pendingRequest.current = controller;
    let timer = 0;
    const photoPolling = Boolean(reconciling || photoPending);
    const end = window.setTimeout(() => {
      controller.abort();
      window.clearTimeout(timer);
      if (reconciling) {
        setReconciling(undefined);
        setPhotoRetry(reconciling.action);
        setPhotoError("Не удалось проверить, сохранилось ли действие.");
      } else if (photoPolling) {
        setError("Не удалось обновить фотоосмотр. Откройте диалог заново.");
      } else {
        setDialog(current => current?.dialog_id === pendingId ? { ...current, pending: false } : current);
      }
    }, photoPolling ? 45_000 : 20_000);
    async function refresh() {
      try {
        const updated = await api<Dialog>(profile, dialogPath(pendingId!), { signal: controller.signal });
        if (controller.signal.aborted) return;
        setDialog((current) => current?.dialog_id === updated.dialog_id && updated.version >= current.version
          ? updated : current);
        if (reconciling) {
          const action = reconciling.action;
          if (updated.messages.some(message => message.photo_id === action.id && (
            action.kind === "upload" ? Boolean(message.photo_added_at) :
              action.kind === "result" ? message.photo_result_id === action.resultId :
                message.photo_stage === action.decision
          ))) {
            acceptPhoto(action);
            window.clearTimeout(end);
            return;
          }
          if (action.kind === "decision" && (
            updated.messages.filter(message => message.photo_added_at && !message.photo_reference).at(-1)?.photo_id !== action.id ||
            updated.messages.some(message => message.photo_id === action.id &&
              ["confirmed", "rejected"].includes(message.photo_stage ?? ""))
          )) {
            setReconciling(undefined);
            setPhotoError("Эта проверка изменилась в другом окне.");
            window.clearTimeout(end);
            return;
          }
        }
        if (reconciling || updated.pending) timer = window.setTimeout(refresh, 650);
      } catch (failure) {
        if (controller.signal.aborted) return;
        if (photoPolling && (!(failure instanceof ApiError) || failure.status === 429 || failure.status >= 500)) {
          timer = window.setTimeout(refresh, 650);
          return;
        }
        window.clearTimeout(end);
        if (reconciling) setReconciling(undefined);
        setError((failure as Error).message);
        setDialog((current) => current && current.dialog_id === pendingId ? { ...current, pending: false } : current);
      }
    }
    timer = window.setTimeout(refresh, reconciling ? 0 : 650);
    return () => { controller.abort(); window.clearTimeout(timer); window.clearTimeout(end); };
  }, [pendingId, profile, reconciling, reconciling ? undefined : photoPending]);

  useEffect(() => {
    const onHistory = () => setLinkedSource(sourceFromLocation());
    window.addEventListener("popstate", onHistory);
    return () => window.removeEventListener("popstate", onHistory);
  }, []);
  useEffect(() => {
    if (active) setLinkedSource(sourceFromLocation());
  }, [active]);

  useLayoutEffect(() => {
    if (source || !openingSource.current) return;
    if (logPane.current) logPane.current.scrollTop = scrollBeforeSource.current.thread;
    window.scrollTo({ top: scrollBeforeSource.current.page, behavior: "instant" });
    openingSource.current.focus({ preventScroll: true });
    openingSource.current = null;
  }, [source]);

  function choose(vid: string, sid: string, force = false) {
    if (!force && vid === vehicleId && sid === sessionId && dialog) return;
    voice.cancel();
    turnRequest.current?.abort();
    turnRequest.current = null;
    pendingRequest.current?.abort();
    openingSource.current = null;
    setTicketOpen(false);
    setResultOpen(false);
    setAwayFromLatest(false);
    if (vid !== vehicleId) {
      historyRequest.current?.abort();
      setSessions([]);
    }
    setVehicleId(vid);
    setSessionId(sid);
    setDialog(undefined);
    setOutgoing(undefined);
    setAttachment(undefined);
    setResultMode(false);
    setFinding("unclear");
    setLinkNewFrame(false);
    setReconciling(undefined);
    setPhotoRetry(undefined);
    setPhotoError("");
    setPhotoStatus("");
    follow.current = true;
    setDraft(readQuestionDraft(profile, vid, sid));
    setError("");
    setDiagnosisError("");
    setWorking(undefined);
    setRestoring(false);
    sessionStorage.removeItem(storageKey);
    setLinkedSource(sourceFromLocation().sourceId ? clearSourceLocation() : sourceFromLocation());
  }

  function beforeContextChange(action: () => void) {
    if (attachment || (activeResultMode && question.trim())) setDiscardPhoto(() => action);
    else action();
  }

  function acceptPhoto(action: PhotoAction) {
    if (action.kind === "upload") {
      setAttachment(undefined);
      setLinkNewFrame(false);
      if (action.origin === "vehicle" && !action.inspectionPhotoId) setFinding("unclear");
    }
    if (action.kind === "result") {
      setResultMode(false);
      setFinding("unclear");
    }
    if (action.kind !== "decision") setQuestion("");
    setReconciling(undefined);
    setPhotoRetry(undefined);
    setPhotoError("");
  }

  async function act(endpoint: TurnAction, { text, photo, retry = false, selection }: {
    text?: string; photo?: PhotoAction; retry?: boolean; selection?: CheckSelection;
  } = {}) {
    const target = selection ?? { vehicleId, sessionId };
    const currentDialog = selection ? undefined : dialog;
    if (turnRequest.current || (!selection && reconciling) || (currentDialog?.pending && !retry)
      || !target.vehicleId || !target.sessionId) return;
    if (photo && !canAttach) return;
    const sendingQuestion = endpoint === "messages" && Boolean(text);
    const firstQuestion = sendingQuestion && !currentDialog?.messages.some(message => message.role === "user");
    voice.cancel();
    const controller = new AbortController();
    const { signal } = controller;
    turnRequest.current = controller;
    setWorking(endpoint);
    setError("");
    if (endpoint === "diagnose") setDiagnosisError("");
    if (photo) {
      setPhotoError("");
      setPhotoRetry(undefined);
      const label = { upload: "Загружаю фото", result: "Сохраняю результат", decision: "Проверяю руководство" };
      setPhotoStatus(label[photo.kind]);
      follow.current = true;
    }
    if (sendingQuestion && text) {
      setOutgoing({ text, first: firstQuestion }); setQuestion(""); follow.current = true;
    }
    let active = currentDialog;
    let submitted = false;
    try {
      if (!active) {
        active = await api<Dialog>(profile, "/dialogs", {
          ...post({ vehicle_id: target.vehicleId, session_id: target.sessionId }), signal,
        });
        if (signal.aborted) return;
        setDialog(active);
        sessionStorage.setItem(storageKey, active.dialog_id);
      }
      submitted = true;
      const updated = photo ? await postPhoto(profile, active, photo, signal)
        : await api<Dialog>(profile, dialogPath(active.dialog_id) + "/" + endpoint, {
          ...post({ version: active.version, ...(text !== undefined ? { question: text } : {}) }), signal,
        });
      if (signal.aborted) return;
      if (firstQuestion) animatedFirstDialog.current = updated.dialog_id;
      setDialog(updated);
      if (photo) acceptPhoto(photo);

    } catch (failure) {
      if (signal.aborted) return;
      if (photo) {
        if (active && submitted && (!(failure instanceof ApiError) || [409, 502, 504].includes(failure.status))) {
          setReconciling({ dialogId: active.dialog_id, action: photo });
        } else setPhotoError((failure as Error).message);
        return;
      }
      if (endpoint === "messages" && text) setQuestion(draft => draft || text);
      const message = (failure as Error).message;
      if (endpoint === "diagnose") setDiagnosisError(message);
      else setError(message);
      if (failure instanceof ApiError && failure.status === 409 && active) {
        const latest = await api<Dialog>(profile, dialogPath(active.dialog_id), { signal }).catch(() => undefined);
        if (!signal.aborted && latest) setDialog(latest);
      }
    } finally {
      if (turnRequest.current === controller) {
        turnRequest.current = null;
        setOutgoing(undefined);
        setWorking(undefined);
        setPhotoStatus("");
      }
    }
  }

  function ask(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (attachment) {
      if (!attachment.origin) return;
      const inspectionPhotoId = attachment.origin === "vehicle" && linkNewFrame
        ? inspection?.confirmed_step?.photo_id : undefined;
      void act("photo", { photo: { kind: "upload", ...attachment, origin: attachment.origin, caption: text, inspectionPhotoId } });
    } else if (activeResultMode && lastPhoto && text) {
      void act("photo", { photo: { kind: "result", id: lastPhoto, resultId: crypto.randomUUID(), text, finding } });
    } else if (text) {
      void act("messages", { text });
    }
  }

  function pickPhoto() {
    if (window.matchMedia("(pointer: coarse)").matches) setPhotoPickerOpen(true);
    else photoInput.current?.click();
  }

  function selectPhoto(file?: File) {
    if (!file) return;
    if (!["image/jpeg", "image/png"].includes(file.type) || file.size > 5 * 1024**2) {
      setPhotoError("Выберите фото в формате JPG или PNG размером до 5 МБ.");
      return;
    }
    setPhotoRetry(undefined);
    setPhotoError("");
    setResultMode(false);
    setLinkNewFrame(false);
    setAttachment({ file, id: crypto.randomUUID() });
    composer.current?.focus();
  }

  function pastePhoto(event: ClipboardEvent<HTMLFormElement>) {
    if (!canAttach || locked || dialog?.pending) return;
    const clipboard = event.clipboardData;
    const image = Array.from(clipboard.files).find(file => file.type.startsWith("image/"))
      ?? Array.from(clipboard.items).find(item => item.kind === "file" && item.type.startsWith("image/"))?.getAsFile();
    if (!image) return;
    event.preventDefault();
    selectPhoto(image);
  }

  function openSource(entry: Evidence, opener: HTMLButtonElement) {
    if (!dialog) return;
    openingSource.current = opener;
    scrollBeforeSource.current = { thread: logPane.current?.scrollTop ?? 0, page: window.scrollY };
    const anchor = new URLSearchParams({ source: entry.source_id, dialog: dialog.dialog_id });
    window.history.pushState({ mechanicSource: true }, "", "#" + anchor);
    setLinkedSource(sourceFromLocation());
  }

  function closeSource() {
    if (window.history.state?.mechanicSource) window.history.back();
    else setLinkedSource(clearSourceLocation());
  }

  const visibleChecks = sessions.length ? sessions
    : context?.latest ? [context.latest] : [];
  const selectedRecording = visibleChecks.find(check => check.session_id === sessionId);
  const recordingDetails = sessions.find(check => check.session_id === sessionId);
  const recordingIssue = recordingDetails && unusableDiagnosis(recordingDetails);
  const diagnosis = dialog?.diagnosis;
  const diagnosisIssue = diagnosis && unusableDiagnosis(diagnosis);
  const currentCheckStatus = diagnosis?.status ?? selectedRecording?.status;
  const currentCheckIssue = diagnosis ? diagnosisIssue : recordingIssue;
  const resultTone = currentCheckIssue ? "check_failed" : currentCheckStatus;
  const visibleTicket = dialog?.ticket && !(dialog.diagnosis && unusableDiagnosis(dialog.diagnosis))
    && !(dialog.injection_timing_inspection === "match" && dialog.ticket.state === "canceled")
    ? dialog.ticket : undefined;
  const openEditor = Boolean(ticketOpen && visibleTicket);
  const canCreateTicket = dialog && diagnosis?.status === "anomaly" && !diagnosisIssue
    && !dialog.ticket && !dialog.injection_timing_inspection;
  const ticketAction = canCreateTicket ? <Button variant="outline" disabled={locked || dialog?.pending}
    onClick={() => { setTicketOpen(true); void act("ticket"); }}>Создать черновик заявки</Button> : visibleTicket && <div className="ticket-summary">
      <Badge variant="secondary">{ticketStateLabel[visibleTicket.state]}{visibleTicket.external_id && <> · <strong>{visibleTicket.external_id}</strong></>}</Badge>
      <Button ref={ticketTrigger} variant="outline" onClick={() => setTicketOpen(true)}>Открыть заявку</Button>
    </div>;
  const starter = sessionId && (recordingIssue || diagnosisIssue
    ? `Какое качество записи ${sessionId}?`
    : `Что передать механику по ${sessionId}?`);
  const animatedFirstIndex = dialog && dialog.dialog_id === animatedFirstDialog.current
    ? dialog.messages.findIndex(message => message.role === "user") : -1;

  function toggleResult() {
    setResultOpen(!resultOpen);
    if (!resultOpen && !diagnosis) void act("diagnose");
  }

  return <>
    <section className="garage" hidden={Boolean(source) || openEditor} aria-label="Диалог диагностики">
      <div className="conversation-desk">
        <ChatHistory profile={profile} disabled={locked} currentId={dialog?.dialog_id} version={dialog?.version}
          vehiclePicker={<VehiclePicker vehicles={vehicles} vehicleId={vehicleId} locked={locked}
            choose={vehicle => beforeContextChange(() => choose(vehicle.vehicle_id, vehicle.latest?.session_id ?? ""))}/>}
          start={() => beforeContextChange(() => { choose(vehicleId, sessionId, true); composer.current?.focus(); })}
          open={id => beforeContextChange(() => { choose(vehicleId, sessionId, true); restore(id); })}/>
        <section className="thread-room" aria-labelledby="chat-heading">
          <header className="thread-heading">
            <div className="thread-titlebar">
              <div className="thread-identity">
                <span className="thread-avatar"><Icon name="wrench"/></span>
                <div>
                  <h1 ref={workspaceTitle} tabIndex={-1} id="chat-heading">Помощник по руководствам</h1>
                  {(context?.engine_model || sessionId) && <p>
                    {context?.engine_model}{context?.engine_model && sessionId && " · "}
                    {sessionId && <span className="thread-recording">Запись {sessionId}</span>}
                  </p>}
                </div>
              </div>
              {sessionId && <Button ref={resultTrigger} variant="outline" className="result-toggle"
                aria-expanded={resultOpen} aria-controls="diagnostic-result"
                aria-label={diagnosis ? "Результат проверки" : "Показать результат проверки"}
                disabled={!resultOpen && !diagnosis && (locked || dialog?.pending)}
                onClick={toggleResult}>
                <Icon name="result"/>Результат
              </Button>}
            </div>
            <div className="thread-context">
              <CheckPicker vehicle={context} vehicleId={vehicleId} sessionId={sessionId}
                checks={visibleChecks} locked={locked} choose={sid => beforeContextChange(() => choose(vehicleId, sid))}/>
              {sessionId && resultTone && <Badge variant="secondary" className="check-status" data-outcome={resultTone}
                title={currentCheckIssue ?? outcome[resultTone].title}>
                <span aria-hidden="true"/>{currentCheckIssue === "Ошибка модели" ? currentCheckIssue : checkStatus[resultTone]}
              </Badge>}
            </div>
          </header>
          <div className="thread-body" data-result-open={resultOpen || undefined}>
          {sessionId && <section id="diagnostic-result" className="result-panel" aria-labelledby="context-title" hidden={!resultOpen}>
            <header className="result-panel-heading">
              <h2 id="context-title">Проверка двигателя</h2>
              <Button type="button" variant="ghost" size="icon" aria-label="Закрыть результат проверки"
                onClick={() => { setResultOpen(false); resultTrigger.current?.focus(); }}><Icon name="close"/></Button>
            </header>
            <div className="result-panel-content">
              {dialog && diagnosis ? <Verdict diagnosis={diagnosis} next={nextCheckStep(dialog, context?.engine_model)} actions={ticketAction}/> :
                working === "diagnose" || dialog?.pending ? <ChatWait label="Загружаем результат проверки"/> :
                  diagnosisError && <>
                    <p className="garage-error" role="alert">{diagnosisError}</p>
                    <Button type="button" variant="outline" disabled={locked || dialog?.pending}
                      onClick={() => void act("diagnose")}>Повторить загрузку результата</Button>
                  </>}
              {!diagnosis && ticketAction}
              {!diagnosis && recordingDetails && <dl className="check-explanation">
                <RecordingQuality quality={recordingDetails.signal_quality}/>
              </dl>}
              {resultOpen && selectedRecording?.audio_url && <ChatRecording
                key={`${vehicleId}:${sessionId}:${selectedRecording.audio_url}`}
                sessionId={sessionId} audioUrl={selectedRecording.audio_url}/>}
            </div>
          </section>}
          <div className="thread-scroll" ref={logPane} tabIndex={0} role="region" aria-label="История сообщений" onScroll={event => {
            const p = event.currentTarget;
            follow.current = p.scrollHeight - p.scrollTop - p.clientHeight < 80;
            setAwayFromLatest(!follow.current);
          }}>
            <div className="thread-flow" role="log" aria-label="Сообщения диалога" data-first-send={outgoing?.first || undefined}>
              {!sessionId &&
                <p className="empty-thread">{vehicleId ? "Для этой машины пока нет записей." : "В парке пока нет машин для проверки."}</p>}
              {starter && !question && !attachment && !activeResultMode && !outgoing &&
                !dialog?.messages.some(message => message.kind !== "verdict") && !locked && !dialog?.pending &&
                <Button variant="outline" className="chat-starter"
                  onClick={() => { setQuestion(draft => draft || starter); composer.current?.focus(); }}>
                  {starter}<Icon name="right"/>
                </Button>}
              {dialog?.messages.map((message, index) => message.kind === "verdict" && diagnosis
                ? <div key={dialog.dialog_id + ":" + index} className="thread-result">
                    <p>{diagnosisIssue ?? outcome[diagnosis.status].title}</p>
                    <Button variant="link" onClick={() => {
                      setResultOpen(true);
                      requestAnimationFrame(() => document.getElementById("check-result-title")?.focus());
                    }}>К результату проверки</Button>
                  </div>
                : <ChatTurn user={message.role === "user"} animate={index >= firstNewMessage && index !== animatedFirstIndex}
                  key={dialog.dialog_id + ":" + index}>
                  {message.role === "user" && message.photo_added_at && message.photo_id &&
                    <ChatPhoto profile={profile} dialogId={dialog.dialog_id} id={message.photo_id}
                      addedAt={message.photo_added_at} checkedAt={message.photo_audio_checked_at}
                      number={photoNumbers.get(message.photo_id)} reference={message.photo_reference} enabled={photoEnabled}/>}
                  {message.photo_result_id ? <small>
                    <span>{photoResultLabels.get(message.photo_result_id)}</span>
                    {message.photo_finding && <><br/>{inspectionFindings[message.photo_finding]}</>}
                  </small> : message.photo_finding && message.photo_finding !== "unclear" &&
                    <small>{inspectionFindings[message.photo_finding]}</small>}
                  <p>{message.text}</p>
                  {message.injection_timing_prompt && dialog.injection_timing_inspection === "pending" &&
                    <div className="chat-photo-actions">
                      {["Метки совпали", "Метки не совпали"].map(result =>
                        <Button variant="outline" key={result} type="button" disabled={locked || dialog.pending}
                          onClick={() => void act("messages", { text: result })}>{result}</Button>)}
                    </div>}
                  {canAttach && message.role === "assistant" && message.photo_stage === "confirm_candidate" &&
                    (message.photo_id !== lastPhoto ? <small>Осмотр продолжен по новому фото</small> :
                      !photoDecision && <div className="chat-photo-actions">
                        <p id={photoConfirmationHintId}>
                          Подтверждение относится к двигателю {context?.engine_model} машины {dialog.vehicle_id}. Чтобы переснять, нажмите «Добавить фото».
                        </p>
                        <Button type="button" disabled={locked || dialog.pending} aria-describedby={photoConfirmationHintId}
                          onClick={() => void act("photo", { photo: { kind: "decision", id: lastPhoto!, decision: "confirmed" } })}>Подтвердить насос</Button>
                        <Button variant="outline" type="button" disabled={locked || dialog.pending}
                          onClick={() => void act("photo", { photo: { kind: "decision", id: lastPhoto!, decision: "rejected" } })}>Другой узел</Button>
                      </div>)}
                  {canAttach && message.photo_id === lastPhoto && message.photo_stage &&
                    ["dark_or_blurry", "too_wide", "context_missing", "other", "no_visible_trace", "rejected"].includes(message.photo_stage) &&
                    <div className="chat-photo-actions"><Button variant="outline" type="button" disabled={locked || dialog.pending}
                      onClick={pickPhoto}>Добавить новое фото</Button></div>}
                  {(message.evidence ?? []).map((entry) =>
                    <Button type="button" variant="outline" className="garage-source" data-verified={entry.verified === true} key={entry.source_id}
                      onClick={(event) => openSource(entry, event.currentTarget)}>
                      {(entry.verified || entry.quote) && <SourcePreview key={`${profile}-${dialog.dialog_id}-${entry.source_id}`}
                        profile={profile} dialogId={dialog.dialog_id} source={entry}/>}
                      <span>{evidenceLabel(entry)}</span>
                      <strong>{entry.manual} · PDF {entry.pdf_page}</strong>
                      <span className="source-open-label">Открыть страницу <Icon name="right"/></span>
                      <small>{entry.quote || entry.text}</small>
                    </Button>)}
                </ChatTurn>)}
              {outgoing && <ChatTurn user animate firstQuestion={outgoing.first} key="outgoing"><p>{outgoing.text}</p></ChatTurn>}
              {(restoring || (busy && working !== "diagnose") || dialog?.pending || reconciling) && !photoRetry &&
                <ChatWait label={reconciling ? "Проверяю, сохранилось ли действие" : photoStatus ||
                  (restoring ? "Открываю сохранённый чат" : outgoing || dialog?.pending ? "Ищу ответ в руководствах" : "Сохраняю изменения")}/>}
              {error && <p className="garage-error" role="alert">{error}</p>}
            </div>
          </div>
          <div className="thread-footer">
            {awayFromLatest && <Button className="latest-message" variant="outline" onClick={() => {
              const pane = logPane.current;
              if (pane) pane.scrollTop = pane.scrollHeight;
              follow.current = true;
              setAwayFromLatest(false);
            }}><ArrowDown />К последнему сообщению</Button>}
            <form className="thread-composer" onSubmit={ask} onPaste={pastePhoto}>
              {canAttach && <>
                <input ref={photoInput} type="file" accept="image/jpeg,image/png" aria-label="Файл для фотоосмотра" hidden
                  onChange={event => { selectPhoto(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }}/>
                <input ref={cameraInput} type="file" accept="image/jpeg,image/png" capture="environment" aria-label="Камера" hidden
                  onChange={event => { selectPhoto(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }}/>
                <PhotoPickerDialog open={photoPickerOpen} onOpenChange={setPhotoPickerOpen}>
                  <DialogContent className="photo-picker" finalFocus={photoTrigger}>
                    <DialogTitle>Добавить фото</DialogTitle>
                    <DialogDescription>Снимите водяной насос и участок под ним. Можно выбрать готовое фото JPG или PNG размером до 5 МБ.</DialogDescription>
                    <Button variant="outline" onClick={() => { setPhotoPickerOpen(false); cameraInput.current?.click(); }}>
                      <Icon name="camera"/>Снять фото
                    </Button>
                    <Button variant="outline" onClick={() => { setPhotoPickerOpen(false); photoInput.current?.click(); }}>
                      <Icon name="photo"/>Выбрать из галереи
                    </Button>
                  </DialogContent>
                </PhotoPickerDialog>
              </>}
              {attachment && <div className="chat-photo-draft">
                {previewUrl && <img src={previewUrl} alt="Предпросмотр фото"/>}
                <div className="chat-photo-draft-fields">
                  <fieldset className="chat-photo-origin" disabled={locked || dialog?.pending}>
                    <legend>Источник снимка</legend>
                    <div>
                      {([["vehicle", "С этой машины"], ["reference", "Для сравнения"]] as const).map(([origin, label]) =>
                        <label key={origin}>
                          <input type="radio" name="photo-origin" value={origin} checked={attachment.origin === origin}
                            onChange={() => {
                              setAttachment({ ...attachment, id: crypto.randomUUID(), origin });
                              setLinkNewFrame(false);
                              setPhotoRetry(undefined);
                            }}/>
                          {label}
                        </label>)}
                    </div>
                  </fieldset>
                  {attachment.origin === "vehicle" && inspection?.confirmed_step && <label>
                    <input type="checkbox" checked={linkNewFrame} disabled={locked || dialog?.pending}
                      onChange={event => {
                        setLinkNewFrame(event.target.checked);
                        setAttachment({ ...attachment, id: crypto.randomUUID() });
                        setPhotoRetry(undefined);
                      }}/>
                    Это тот же насос
                  </label>}
                </div>
                <Button variant="ghost" size="icon" type="button" className="chat-photo-remove" aria-label="Убрать" title="Убрать фото"
                  disabled={locked || dialog?.pending} onClick={() => {
                    setAttachment(undefined); setLinkNewFrame(false); setPhotoError(""); setPhotoRetry(undefined);
                    composer.current?.focus();
                  }}><Icon name="close"/></Button>
              </div>}
              {resultAvailable && !attachment && <label className="chat-photo-result">
                <input type="checkbox" checked={activeResultMode} disabled={locked || dialog?.pending}
                  onChange={event => {
                    setResultMode(event.target.checked);
                    if (!event.target.checked) { setFinding("unclear"); setPhotoRetry(undefined); }
                    composer.current?.focus();
                  }}/>
                Результат осмотра
              </label>}
              {activeResultMode && <label className="chat-photo-result">
                Что подтверждено
                <select className="native-select" value={finding} disabled={locked || dialog?.pending} onChange={event => {
                  setFinding(event.target.value as InspectionFinding);
                  setPhotoRetry(undefined);
                }}>
                  {Object.entries(inspectionFindings).map(([value, label]) =>
                    <option key={value} value={value}>{label}</option>)}
                </select>
              </label>}
              <div className="composer-bar" data-first-send={outgoing?.first || undefined}>
                {canAttach && <Button ref={photoTrigger} variant="ghost" size="icon" type="button" className="chat-attach"
                  data-attached={Boolean(attachment)} aria-label={attachment ? "Заменить фото" : "Добавить фото"}
                  title={attachment ? "Заменить фото" : "Добавить фото или вставить снимок в поле сообщения"}
                  disabled={locked || dialog?.pending} onClick={pickPhoto}>
                  <Icon name="attachment"/>
                </Button>}
                <label className="sr-only" htmlFor="question">{attachment ? "Заметка к снимку"
                  : activeResultMode ? "Результат осмотра" : "Вопрос механику"}</label>
                <Textarea id="question" ref={composer} rows={1}
                  maxLength={attachment || activeResultMode ? 1000 : 1500}
                  placeholder={attachment ? "Заметка к снимку…" :
                    activeResultMode ? "Опишите результат…" : "Ваш вопрос…"} value={question}
                  onChange={e => {
                    setQuestion(e.target.value);
                    if (attachment) setAttachment({ ...attachment, id: crypto.randomUUID() });
                    if (attachment || activeResultMode) setPhotoRetry(undefined);
                  }} disabled={restoring || Boolean((attachment || activeResultMode) && locked)}
                  onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault(); if (!locked && !dialog?.pending) e.currentTarget.form?.requestSubmit();
                  } }}/>
                {voice.supported && !attachment && !activeResultMode && <Button variant="ghost" size="icon"
                  type="button" className="chat-voice" data-active={voiceActive || undefined}
                  aria-label={voiceActive ? "Остановить диктовку" : "Ввести голосом"}
                  title={voiceActive ? "Остановить диктовку" : "Ввести голосом"}
                  disabled={!canDictate || voice.phase === "stopping"} onClick={voice.toggle}>
                  <Icon name={voiceActive ? "stop" : "mic"}/>
                </Button>}
                <Button type="submit" size="icon" className="chat-send" title={sendLabel} aria-label={sendLabel}
                  disabled={locked || dialog?.pending || (attachment ? !attachment.origin : !question.trim()) || !sessionId}>
                  <Icon name={activeResultMode ? "check" : "send"}/>
                </Button>
              </div>
              {voiceStatus && <p className="chat-voice-status" data-error={Boolean(voice.error)} role="status">{voiceStatus}</p>}
              {photoError && <p className="garage-error" role="alert">{photoError}</p>}
              {photoRetry && <Button variant="outline" type="button" className="chat-photo-add" disabled={locked}
                onClick={() => void act("photo", { photo: photoRetry, retry: true })}>Повторить действие</Button>}
            </form>
          </div>
          </div>
        </section>
      </div>
    </section>
    {dialog && visibleTicket && <div hidden={Boolean(source) || !openEditor}>
      <Suspense fallback={<p role="status">Открываем заявку…</p>}>
        <TicketPreview key={dialog.dialog_id + ":" + visibleTicket.id} profile={profile} visible={openEditor && !source}
          close={() => { setTicketOpen(false); requestAnimationFrame(() => ticketTrigger.current?.focus()); }}
          dialogId={dialog.dialog_id} dialogVersion={dialog.version} warning={dialog.diagnosis?.signal_quality === "warning"}
          confirmationDisabled={locked || Boolean(dialog.pending) || dialog.diagnosis?.status !== "anomaly"
            || Boolean(dialog.injection_timing_inspection && dialog.injection_timing_inspection !== "mismatch")
            || Boolean(unusableDiagnosis(dialog.diagnosis))}
          ticket={visibleTicket} evidence={evidence} openSource={openSource} onRefresh={() => void act("ticket")}
          onChange={ticket => setDialog(current => current?.dialog_id === dialog.dialog_id ? { ...current, ticket } : current)}/>
      </Suspense>
    </div>}
    {source && dialog && <SourcePage key={dialog.dialog_id + ":" + source.source_id} profile={profile} dialogId={dialog.dialog_id} source={source} back={closeSource}/>}
    <AlertDialog open={active && Boolean(discardPhoto)} onOpenChange={open => { if (!open) setDiscardPhoto(undefined); }}>
      <AlertDialogContent>
        <AlertDialogTitle>Продолжить без отправки фотоосмотра?</AlertDialogTitle>
        <AlertDialogDescription>Вы начали фотоосмотр. Можно вернуться и отправить его или перейти дальше без снимка и заметки.</AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Вернуться к фотоосмотру</AlertDialogCancel>
          <Button variant="destructive" onClick={() => { discardPhoto?.(); setDiscardPhoto(undefined); }}>Продолжить без отправки</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </>;
}
