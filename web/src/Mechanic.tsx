import { ChatHistory } from "./ChatHistory";
import { Icon } from "./Icon";
import { type ClipboardEvent, type FormEvent, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  api, ApiError, type Check, type Diagnosis, type Dialog, dialogPath, type Evidence, evidenceLabel,
  confidenceMinimum, type InspectionFinding, inspectionFindings, outcome, post, postPhoto, type PhotoAction, type PhotoOrigin, type Profile, qualityLabel, scoreLabel, unusableDiagnosis,
  type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";
import { SourcePage } from "./SourcePage";
import { SourcePreview } from "./SourcePreview";
import { MachinePicker } from "./MachinePicker";
import { TicketPreview } from "./TicketPreview";
import { ChatTurn, ChatWait } from "./ChatTurn";
import { ChatPhoto } from "./ChatPhoto";
import { useVoiceInput } from "./useVoiceInput";
import "./mechanic.css";
import "./chat.css";

type Selection = { vehicleId: string; sessionId: string; nonce: number };

function Verdict({ diagnosis }: { diagnosis: Diagnosis }) {
  const copy = outcome[diagnosis.model_conflict ? "check_failed" : diagnosis.status];
  const unusable = unusableDiagnosis(diagnosis);
  const [expanded, setExpanded] = useState(false);
  const metricsId = useId();
  return <article className={`garage-result garage-result--${diagnosis.model_conflict ? "check_failed" : diagnosis.status}`}>
    <div className="garage-result-main">
      <span className="garage-indicator" aria-hidden="true">{copy.icon}</span>
      <div>
        <h2>{unusable ?? copy.title}</h2>
        {!unusable && diagnosis.anomaly_title && <strong>Инженерная гипотеза — {diagnosis.anomaly_title}</strong>}
        {diagnosis.model_conflict ? <p>{diagnosis.model_conflict}</p>
          : unusable ? <p>По этой записи нельзя сделать вывод о двигателе или оформить заявку.
          {diagnosis.confidence !== null && diagnosis.confidence < confidenceMinimum
            && <> Минимальная уверенность для вывода — {scoreLabel(confidenceMinimum)}.</>}
        </p>
          : <p>{diagnosis.description}</p>}
        {diagnosis.signal_quality === "warning" && <p className="garage-caution">⚠ Запись с помехами</p>}
      </div>
    </div>
    {!diagnosis.model_conflict &&
      <div className="garage-next"><strong>Следующий шаг</strong><p>{unusable ? outcome.check_failed.next : copy.next}</p></div>}
    <div className="garage-telemetry">
      <button type="button" className="metrics-toggle" aria-expanded={expanded} aria-controls={metricsId}
        onClick={() => setExpanded(open => !open)}>
        <Icon name="down"/>Показатели и качество записи
      </button>
      <div id={metricsId} className="metrics-fold" data-open={expanded} inert={!expanded}>
        <div><dl>
        <div><dt>Оценка отклонения</dt><dd>{scoreLabel(diagnosis.anomaly_score)}</dd></div>
        <div><dt>Уверенность модели</dt><dd>{scoreLabel(diagnosis.confidence)} · порог {scoreLabel(confidenceMinimum)}</dd></div>
        <div><dt>Качество сигнала</dt><dd>{qualityLabel[diagnosis.signal_quality]}</dd></div>
        <div><dt>Версия модели</dt><dd>{diagnosis.model_version}</dd></div>
        <div><dt>Источник результата</dt><dd>Mock ML · {diagnosis.session_id}</dd></div>
        {!unusable && diagnosis.anomaly_type && <div><dt>Код сигнала</dt><dd>{diagnosis.anomaly_type}</dd></div>}
      </dl></div>
      </div>
    </div>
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

export function Mechanic({ profile, vehicles, selection }: {
  profile: Profile;
  vehicles: Vehicle[];
  selection?: Selection;
}) {
  const storageKey = "mechanic-dialog:" + profile;
  const [dialog, setDialog] = useState<Dialog>();
  const [vehicleId, setVehicleId] = useState(vehicles[0]?.vehicle_id ?? "");
  const [sessionId, setSessionId] = useState(vehicles[0]?.latest.session_id ?? "");
  const [sessions, setSessions] = useState<Check[]>([]);
  const [question, setQuestion] = useState("");
  const [outgoing, setOutgoing] = useState<string>();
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
  const photoPicker = useRef<HTMLDialogElement>(null);
  const logPane = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    const pane = logPane.current;
    if (pane && follow.current) pane.scrollTop = pane.scrollHeight;
  }, [dialog?.dialog_id, dialog?.messages.length, dialog?.pending, outgoing]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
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
  const canDictate = Boolean(sessionId) && !locked && !dialog?.pending && !source && !attachment && !activeResultMode;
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
    choose(selection.vehicleId, selection.sessionId);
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
    if (!linkedSource.sourceId && openingSource.current) openingSource.current.focus();
  }, [linkedSource]);

  function choose(vid: string, sid: string, force = false) {
    if (!force && vid === vehicleId && sid === sessionId && dialog) return;
    voice.cancel();
    turnRequest.current?.abort();
    turnRequest.current = null;
    pendingRequest.current?.abort();
    openingSource.current = null;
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
    setQuestion("");
    setError("");
    setBusy(false);
    setRestoring(false);
    sessionStorage.removeItem(storageKey);
    setLinkedSource(sourceFromLocation().sourceId ? clearSourceLocation() : sourceFromLocation());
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

  async function act(endpoint: "diagnose" | "messages" | "ticket" | "photo",
                     text?: string, photo?: PhotoAction, retry = false) {
    if (turnRequest.current || reconciling || (dialog?.pending && !retry) || !vehicleId || !sessionId) return;
    if (photo && !canAttach) return;
    voice.cancel();
    const controller = new AbortController();
    const { signal } = controller;
    turnRequest.current = controller;
    setBusy(true);
    setError("");
    if (photo) {
      setPhotoError("");
      setPhotoRetry(undefined);
      const label = { upload: "Загружаю фото", result: "Сохраняю результат", decision: "Проверяю руководство" };
      setPhotoStatus(label[photo.kind]);
      follow.current = true;
    }
    if (endpoint === "messages" && text) {
      setOutgoing(text); setQuestion(""); follow.current = true;
    }
    let active = dialog;
    let submitted = false;
    try {
      if (!active) {
        active = await api<Dialog>(profile, "/dialogs", {
          ...post({ vehicle_id: vehicleId, session_id: sessionId }), signal,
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
      setError((failure as Error).message);
      if (failure instanceof ApiError && failure.status === 409 && active) {
        const latest = await api<Dialog>(profile, dialogPath(active.dialog_id), { signal }).catch(() => undefined);
        if (!signal.aborted && latest) setDialog(latest);
      }
    } finally {
      if (turnRequest.current === controller) {
        turnRequest.current = null;
        setOutgoing(undefined);
        setBusy(false);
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
      void act("photo", undefined, { kind: "upload", ...attachment, origin: attachment.origin, caption: text, inspectionPhotoId });
    } else if (activeResultMode && lastPhoto && text) {
      void act("photo", undefined, { kind: "result", id: lastPhoto, resultId: crypto.randomUUID(), text, finding });
    } else if (text) {
      void act("messages", text);
    }
  }

  function pickPhoto() {
    if (window.matchMedia("(pointer: coarse)").matches) photoPicker.current?.showModal();
    else photoInput.current?.click();
  }

  function selectPhoto(file?: File) {
    if (!file) return;
    if (!["image/jpeg", "image/png"].includes(file.type) || file.size > 5 * 1024**2) {
      setPhotoError("Выберите JPEG или PNG размером до 5 МиБ.");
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
    const anchor = new URLSearchParams({ source: entry.source_id, dialog: dialog.dialog_id });
    window.history.pushState({ mechanicSource: true }, "", "#" + anchor);
    setLinkedSource(sourceFromLocation());
  }

  function closeSource() {
    if (window.history.state?.mechanicSource) window.history.back();
    else setLinkedSource(clearSourceLocation());
  }

  const visibleChecks = sessions.length ? sessions
    : context ? [context.latest] : [];
  return <>
    <section className="garage" hidden={Boolean(source)} aria-label="Диалог диагностики">
      <div className="conversation-desk">
      <ChatHistory profile={profile} disabled={locked} currentId={dialog?.dialog_id} version={dialog?.version}
        start={() => {choose(vehicleId, sessionId, true); composer.current?.focus();}}
        open={id => {choose(vehicleId, sessionId, true); restore(id);}}/>
      <header className="thread-heading">
        <h1>Чат с механиком</h1>
        <MachinePicker vehicles={vehicles} vehicle={context} vehicleId={vehicleId} sessionId={sessionId}
          checks={visibleChecks} locked={locked} choose={choose}/>
      </header>
      <section className="thread-room" aria-label="Чат с механиком">
        <div className="thread-scroll" ref={logPane} onScroll={event => {
          const p = event.currentTarget; follow.current = p.scrollHeight - p.scrollTop - p.clientHeight < 80;
        }}>
        <div className="thread-flow" role="log" aria-label="Сообщения диалога">
          {!outgoing && !dialog?.messages.length && !dialog?.diagnosis && !busy && !restoring &&
            <div className="thread-welcome"><div className="welcome-signal" aria-hidden="true"><i/><i/><i/><i/><i/></div><span className="chat-mark" aria-hidden="true"><img className="mechanic-mark" src="/mechanic-mark.png" alt=""/></span>
              <h2>Что проверяем?</h2><p>Спросите о двигателе или получите результат акустической диагностики выбранной записи.</p>
              <div className="chat-starters">{["Как проверить зазор клапанов?", "Какая рабочая температура охлаждающей жидкости?"].map(prompt =>
                <button key={prompt} onClick={() => { setQuestion(prompt); composer.current?.focus(); }}>{prompt}<Icon name="diagonal"/></button>)}</div>
            </div>}
          {dialog?.diagnosis && <Verdict diagnosis={dialog.diagnosis}/>}
          {dialog?.messages.filter((message) => message.kind !== "verdict" || !dialog.diagnosis)
            .map((message, index) => <ChatTurn user={message.role === "user"} animate={index >= dialog.messages.length - 2} key={dialog.dialog_id + ":" + index}>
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
                    <button key={result} type="button" disabled={locked || dialog.pending}
                      onClick={() => void act("messages", result)}>{result}</button>)}
                </div>}
              {canAttach && message.role === "assistant" && message.photo_stage === "confirm_candidate" &&
                (message.photo_id !== lastPhoto ? <small>Осмотр продолжен по новому фото</small> :
                  !photoDecision && <div className="chat-photo-actions">
                    <p id={photoConfirmationHintId}>
                      Подтверждение относится к двигателю {context?.engine_model} машины {dialog.vehicle_id}. Чтобы переснять, нажмите «Добавить фото».
                    </p>
                    <button type="button" disabled={locked || dialog.pending} aria-describedby={photoConfirmationHintId}
                      onClick={() => void act("photo", undefined, { kind: "decision", id: lastPhoto!, decision: "confirmed" })}>Подтвердить насос</button>
                    <button type="button" disabled={locked || dialog.pending}
                      onClick={() => void act("photo", undefined, { kind: "decision", id: lastPhoto!, decision: "rejected" })}>Другой узел</button>
                  </div>)}
              {canAttach && message.photo_id === lastPhoto && message.photo_stage &&
                ["dark_or_blurry", "too_wide", "context_missing", "other", "no_visible_trace", "rejected"].includes(message.photo_stage) &&
                <div className="chat-photo-actions"><button type="button" disabled={locked || dialog.pending}
                  onClick={pickPhoto}>Добавить новое фото</button></div>}
              {(message.evidence ?? []).map((entry) =>
                <button type="button" className="garage-source" key={entry.source_id}
                  onClick={(event) => openSource(entry, event.currentTarget)}>
                  {(entry.verified || entry.quote) && <SourcePreview key={`${profile}-${dialog.dialog_id}-${entry.source_id}`}
                    profile={profile} dialogId={dialog.dialog_id} source={entry}/>}
                  <span>{evidenceLabel(entry)}</span>
                  <strong>{entry.manual} · PDF {entry.pdf_page}</strong>
                  <small>{entry.quote || entry.text}</small>
                </button>)}
            </ChatTurn>)}
          {outgoing && <ChatTurn user animate key="outgoing"><p>{outgoing}</p></ChatTurn>}
          {(restoring || busy || dialog?.pending || reconciling) && !photoRetry &&
            <ChatWait label={reconciling ? "Проверяю, сохранилось ли действие" : photoStatus ||
              (restoring ? "Восстанавливаю диалог" : outgoing || dialog?.pending ? "Ищу в руководствах" : "Выполняю запрос")}/>}
          {error && <p className="garage-error" role="alert">{error}</p>}
          {dialog?.diagnosis?.status === "anomaly" && !unusableDiagnosis(dialog.diagnosis) && !dialog.ticket &&
            !dialog.injection_timing_inspection &&
            <button className="garage-ticket-action" disabled={locked || dialog.pending} onClick={() => void act("ticket")}>Создать заявку</button>}
        </div>
        </div>
        <div className="thread-footer">
          <form className="thread-composer" onSubmit={ask} onPaste={pastePhoto}>
            {canAttach && <>
              <input ref={photoInput} type="file" accept="image/jpeg,image/png" aria-label="Файл для фотоосмотра" hidden
                onChange={event => { selectPhoto(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }}/>
              <input ref={cameraInput} type="file" accept="image/jpeg,image/png" capture="environment" aria-label="Камера" hidden
                onChange={event => { selectPhoto(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }}/>
              <dialog ref={photoPicker} className="chat-photo-modal chat-photo-picker" aria-label="Добавить фото">
                <div className="chat-photo-picker-heading">
                  <h2>Добавить фото</h2>
                  <button type="button" aria-label="Отмена" onClick={() => photoPicker.current?.close()}>
                    <Icon name="close"/>
                  </button>
                </div>
                <button type="button" className="chat-photo-choice"
                  onClick={() => { photoPicker.current?.close(); cameraInput.current?.click(); }}>
                  <Icon name="camera"/>Снять фото
                </button>
                <button type="button" className="chat-photo-choice"
                  onClick={() => { photoPicker.current?.close(); photoInput.current?.click(); }}>
                  <Icon name="photo"/>Выбрать из галереи
                </button>
              </dialog>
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
              <button type="button" className="chat-photo-remove" aria-label="Убрать" title="Убрать фото"
                disabled={locked || dialog?.pending} onClick={() => {
                  setAttachment(undefined); setLinkNewFrame(false); setPhotoError(""); setPhotoRetry(undefined);
                  composer.current?.focus();
                }}><Icon name="close"/></button>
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
              <select value={finding} disabled={locked || dialog?.pending} onChange={event => {
                setFinding(event.target.value as InspectionFinding);
                setPhotoRetry(undefined);
              }}>
                {Object.entries(inspectionFindings).map(([value, label]) =>
                  <option key={value} value={value}>{label}</option>)}
              </select>
            </label>}
            <textarea id="question" ref={composer} rows={2}
              aria-label={attachment ? "Заметка к снимку" : activeResultMode ? "Результат осмотра" : "Вопрос механику"}
              maxLength={attachment || activeResultMode ? 1000 : 1500}
              placeholder={attachment ? "Что видно или где сделан снимок…" :
                activeResultMode ? "Что вы увидели или измерили?" : "Спросите о двигателе…"} value={question}
              onChange={e => {
                setQuestion(e.target.value);
                if (attachment) setAttachment({ ...attachment, id: crypto.randomUUID() });
                if (attachment || activeResultMode) setPhotoRetry(undefined);
              }} disabled={restoring || Boolean((attachment || activeResultMode) && locked)}
              onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault(); if (!locked && !dialog?.pending) e.currentTarget.form?.requestSubmit();
              } }}/>
            <div className="composer-tools">
              <div className="composer-secondary">
                {canAttach && <button type="button" className="chat-attach" data-attached={Boolean(attachment)}
                  aria-label={attachment ? "Заменить фото" : "Добавить фото"}
                  title={attachment ? "Заменить фото" : "Добавить фото или вставить снимок в поле сообщения"}
                  disabled={locked || dialog?.pending} onClick={pickPhoto}>
                  <Icon name="attachment"/>
                </button>}
                <button type="button" className="diagnose-shortcut" aria-label="Проверить звук двигателя"
                  title="Показать результат проверки выбранной записи двигателя"
                  disabled={locked || dialog?.pending || !sessionId} onClick={() => { follow.current = true; void act("diagnose"); }}>
                  <Icon name="pulse"/><span>Проверить звук<span className="diagnose-shortcut-detail"> двигателя</span></span>
                </button>
              </div>
              <div className="composer-send-tools">
                {voice.supported && !attachment && !activeResultMode && <button
                  type="button" className="chat-voice" data-active={voiceActive || undefined}
                  aria-label={voiceActive ? "Остановить диктовку" : "Ввести голосом"}
                  title={voiceActive ? "Остановить диктовку" : "Ввести голосом"}
                  disabled={!canDictate || voice.phase === "stopping"} onClick={voice.toggle}>
                  <Icon name={voiceActive ? "stop" : "mic"}/>
                </button>}
                <button type="submit" className="chat-send"
                  title={sendLabel}
                  aria-label={sendLabel}
                  disabled={locked || dialog?.pending || (attachment ? !attachment.origin : !question.trim()) || !sessionId}>
                  <Icon name="send"/>
                </button>
              </div>
            </div>
            {voiceStatus && <p className="chat-voice-status" data-error={Boolean(voice.error)} role="status">{voiceStatus}</p>}
            {photoError && <p className="garage-error" role="alert">{photoError}</p>}
            {photoRetry && <button type="button" className="chat-photo-add" disabled={locked}
              onClick={() => void act("photo", undefined, photoRetry, true)}>Повторить фотоход</button>}
          </form>
        </div>
      </section>
      </div>
      {dialog?.ticket && !(dialog.diagnosis && unusableDiagnosis(dialog.diagnosis))
        && !(dialog.injection_timing_inspection === "match" && dialog.ticket.state === "canceled")
        && <TicketPreview key={`${dialog.ticket.id}:${dialog.ticket.version}`} profile={profile}
        dialogId={dialog.dialog_id} dialogVersion={dialog.version} warning={dialog.diagnosis?.signal_quality === "warning"}
        confirmationDisabled={locked || Boolean(dialog.pending) || dialog.diagnosis?.status !== "anomaly"
          || Boolean(dialog.injection_timing_inspection && dialog.injection_timing_inspection !== "mismatch")
          || Boolean(unusableDiagnosis(dialog.diagnosis))}
        ticket={dialog.ticket} evidence={evidence} openSource={openSource} onRefresh={() => void act("ticket")}
        onChange={(ticket) => setDialog((current) => current?.dialog_id === dialog.dialog_id ? { ...current, ticket } : current)}/>}
    </section>
    {source && dialog && <SourcePage profile={profile} dialogId={dialog.dialog_id} source={source} back={closeSource}/>}
  </>;
}
