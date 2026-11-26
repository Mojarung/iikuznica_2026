import { type FormEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  api, ApiError, type Check, checkDate, type Diagnosis, type Dialog, dialogPath, type Evidence, evidenceLabel,
  outcome, post, type Profile, qualityLabel, scoreLabel, type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";
import { SourcePage } from "./SourcePage";
import { SourcePreview } from "./SourcePreview";
import { VehiclePhoto } from "./VehiclePhoto";
import { TicketPreview } from "./TicketPreview";
import "./mechanic.css";

type Selection = { vehicleId: string; sessionId: string; nonce: number };

function Verdict({ diagnosis }: { diagnosis: Diagnosis }) {
  const copy = outcome[diagnosis.status];
  return <article className={`garage-result garage-result--${diagnosis.status}`}>
    <div className="garage-result-main">
      <span className="garage-indicator" aria-hidden="true">{copy.icon}</span>
      <div>
        <h2>{copy.title}</h2>
        {diagnosis.anomaly_title && <strong>{diagnosis.anomaly_title}</strong>}
        <p>{diagnosis.description}</p>
        {diagnosis.signal_quality === "warning" && <p className="garage-caution">⚠ Запись с помехами</p>}
      </div>
    </div>
    <div className="garage-next"><strong>Следующий шаг</strong><p>{copy.next}</p></div>
    <details className="garage-telemetry">
      <summary>Показатели и качество записи</summary>
      <dl>
        <div><dt>Оценка отклонения</dt><dd>{scoreLabel(diagnosis.anomaly_score)}</dd></div>
        <div><dt>Уверенность модели</dt><dd>{scoreLabel(diagnosis.confidence)}</dd></div>
        <div><dt>Качество сигнала</dt><dd>{qualityLabel[diagnosis.signal_quality]}</dd></div>
        <div><dt>Версия модели</dt><dd>{diagnosis.model_version}</dd></div>
        <div><dt>Источник результата</dt><dd>Mock ML · {diagnosis.session_id}</dd></div>
        {diagnosis.anomaly_type && <div><dt>Код сигнала</dt><dd>{diagnosis.anomaly_type}</dd></div>}
      </dl>
    </details>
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
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(!selection && Boolean(sessionStorage.getItem(storageKey)));
  const [linkedSource, setLinkedSource] = useState(sourceFromLocation);
  const turnRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const pendingRequest = useRef<AbortController | null>(null);
  const openingSource = useRef<HTMLButtonElement | null>(null);
  const previousSelection = useRef<number | undefined>(undefined);
  const context = vehicles.find((vehicle) => vehicle.vehicle_id === vehicleId);
  const evidence = dialog?.messages.flatMap((message) => message.evidence ?? []) ?? [];
  const source = linkedSource.dialogId === dialog?.dialog_id
    ? evidence.find((item) => item.source_id === linkedSource.sourceId)
    : undefined;

  useEffect(() => {
    const id = sessionStorage.getItem(storageKey);
    if (id && !selection) {
      const controller = new AbortController();
      turnRequest.current = controller;
      api<Dialog>(profile, dialogPath(id), { signal: controller.signal })
        .then((saved) => {
          if (controller.signal.aborted) return;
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
    return () => {
      turnRequest.current?.abort();
      turnRequest.current = null;
    };
  }, [profile, storageKey]); // Restore only on entry. Fleet selection starts a new context.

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

  const pendingId = dialog?.pending ? dialog.dialog_id : undefined;
  useEffect(() => {
    if (!pendingId) return;
    const controller = new AbortController();
    pendingRequest.current = controller;
    let timer: number;
    const deadline = Date.now() + 20_000;
    async function refresh() {
      try {
        const updated = await api<Dialog>(profile, dialogPath(pendingId!), { signal: controller.signal });
        if (controller.signal.aborted) return;
        setDialog((current) => current?.dialog_id === updated.dialog_id && updated.version >= current.version
          ? { ...updated, pending: updated.pending && Date.now() < deadline } : current);
        if (updated.pending && Date.now() < deadline) timer = window.setTimeout(refresh, 650);
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError((failure as Error).message);
        setDialog((current) => current && current.dialog_id === pendingId ? { ...current, pending: false } : current);
      }
    }
    timer = window.setTimeout(refresh, 650);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [pendingId, profile]);

  useEffect(() => {
    const onHistory = () => setLinkedSource(sourceFromLocation());
    window.addEventListener("popstate", onHistory);
    return () => window.removeEventListener("popstate", onHistory);
  }, []);

  useEffect(() => {
    if (!linkedSource.sourceId && openingSource.current) openingSource.current.focus();
  }, [linkedSource]);

  function choose(vid: string, sid: string) {
    if (vid === vehicleId && sid === sessionId && dialog) return;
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
    setQuestion("");
    setError("");
    setBusy(false);
    setRestoring(false);
    sessionStorage.removeItem(storageKey);
    setLinkedSource(sourceFromLocation().sourceId ? clearSourceLocation() : sourceFromLocation());
  }

  async function act(endpoint: "diagnose" | "messages" | "ticket", text?: string) {
    if (turnRequest.current || dialog?.pending || !vehicleId || !sessionId) return;
    const controller = new AbortController();
    const { signal } = controller;
    turnRequest.current = controller;
    setBusy(true);
    setError("");
    let active = dialog;
    try {
      if (!active) {
        active = await api<Dialog>(profile, "/dialogs", {
          ...post({ vehicle_id: vehicleId, session_id: sessionId }), signal,
        });
        if (signal.aborted) return;
        setDialog(active);
        sessionStorage.setItem(storageKey, active.dialog_id);
      }
      const updated = await api<Dialog>(profile, dialogPath(active.dialog_id) + "/" + endpoint, {
        ...post({ version: active.version, ...(text !== undefined ? { question: text } : {}) }), signal,
      });
      if (signal.aborted) return;
      setDialog(updated);
      if (endpoint === "messages") setQuestion("");
    } catch (failure) {
      if (signal.aborted) return;
      setError((failure as Error).message);
      if (failure instanceof ApiError && failure.status === 409 && active) {
        const latest = await api<Dialog>(profile, dialogPath(active.dialog_id), { signal }).catch(() => undefined);
        if (!signal.aborted && latest) setDialog(latest);
      }
    } finally {
      if (turnRequest.current === controller) {
        turnRequest.current = null;
        setBusy(false);
      }
    }
  }

  function ask(event: FormEvent) {
    event.preventDefault();
    if (question.trim()) void act("messages", question.trim());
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

  const visibleVehicles = vehicles.filter(({ vehicle_id, garage_no }) =>
    !filter.trim() || (vehicle_id + " " + garage_no).toLowerCase().includes(filter.toLowerCase().trim())
      || vehicle_id === vehicleId);
  const visibleChecks = sessions.length ? sessions
    : context ? [context.latest] : [];
  const locked = restoring || busy;
  return <>
    <section className="garage" hidden={Boolean(source)} aria-label="Диалог диагностики">
      <header className="garage-heading"><h1>Диагностика двигателя</h1></header>
      <div className="garage-workspace">
        {context && <aside className="garage-poster" aria-label="Паспорт машины">
          <VehiclePhoto model={context.model} engine={context.engine_model}/>
          <div className="garage-passport">
            <span className="garage-registration">{context.vehicle_id}</span>
            <h2>{context.model || context.make}</h2>
            <dl><div><dt>Двигатель</dt><dd>{context.engine_model}</dd></div>
              <div><dt>Гаражный номер</dt><dd>{context.garage_no}</dd></div></dl>
          </div>
        </aside>}
        <section className="garage-controls" aria-labelledby="context-title">
          <header><h2 id="context-title">Проверка</h2>{sessionId && <span>{sessionId}</span>}</header>
          <label className="garage-field">Поиск машины
            <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)}
              placeholder="Госномер или гаражный номер" disabled={locked}/>
          </label>
          <div className="garage-field"><label htmlFor="vehicle-select">Машина</label>
            <select id="vehicle-select" value={vehicleId} disabled={locked || !vehicles.length} onChange={(event) => {
              const selected = vehicles.find((vehicle) => vehicle.vehicle_id === event.target.value);
              if (selected) choose(selected.vehicle_id, selected.latest.session_id);
            }}>
              {visibleVehicles.map((vehicle) => <option key={vehicle.vehicle_id} value={vehicle.vehicle_id}>
                {vehicle.vehicle_id} · {vehicle.garage_no}
              </option>)}
            </select>
          </div>
          <div className="garage-field"><label htmlFor="check-select">Дата проверки</label>
            <select id="check-select" value={sessionId} disabled={locked || !visibleChecks.length}
              onChange={(event) => choose(vehicleId, event.target.value)}>
              {visibleChecks.map((check) => <option key={check.session_id} value={check.session_id}>
                {checkDate(check.checked_at)} · {check.session_id}
              </option>)}
            </select>
          </div>
          <button className="garage-action" type="button" disabled={locked || dialog?.pending || !sessionId}
            onClick={() => void act("diagnose")}>Получить результат диагностики<span aria-hidden="true">↗</span></button>
        </section>
        <div className="garage-result-area" aria-live="polite" aria-atomic="true">
          {dialog?.diagnosis && <Verdict diagnosis={dialog.diagnosis}/>}
        </div>
      </div>
      <section className="garage-journal" aria-labelledby="dialog-title">
        <header><h2 id="dialog-title">Диалог</h2>{context && <span>{context.vehicle_id} · {sessionId}</span>}</header>
        <div className="garage-log" role="log" aria-label="Сообщения диалога">
          {dialog?.messages.filter((message) => message.kind !== "verdict" || !dialog.diagnosis)
            .map((message, index) => <article className={`garage-entry garage-entry--${message.role}`} key={index}>
              <span className="garage-speaker">{message.role === "user" ? "Вы" : "Цифровой механик"}</span>
              <p>{message.text}</p>
              {(message.evidence ?? []).map((entry) =>
                <button type="button" className="garage-source" key={entry.source_id}
                  onClick={(event) => openSource(entry, event.currentTarget)}>
                  {(entry.verified || entry.quote) && <SourcePreview key={`${profile}-${dialog.dialog_id}-${entry.source_id}`}
                    profile={profile} dialogId={dialog.dialog_id} source={entry}/>}
                  <span>{evidenceLabel(entry)}</span>
                  <strong>{entry.manual} · PDF {entry.pdf_page}</strong>
                  <small>{entry.quote || entry.text}</small>
                </button>)}
            </article>)}
        </div>
        {!(dialog?.messages.length || dialog?.diagnosis) && <div className="garage-prompts">
          {["Как проверить зазор клапанов?", "Какая рабочая температура охлаждающей жидкости?"].map(prompt =>
            <button key={prompt} type="button" onClick={() => {
              setQuestion(prompt); document.getElementById("question")?.focus();
            }}>{prompt}</button>)}
        </div>}
        <div className="garage-status" role="status">{restoring ? "Восстанавливаем диалог…" : busy ? "Выполняем запрос…" :
          dialog?.pending ? "Ищем основания в руководствах…" : ""}</div>
        {error && <p className="garage-error" role="alert">{error}</p>}
        <form className="garage-compose" onSubmit={ask}>
          <input id="question" aria-label="Вопрос механику" type="text" inputMode="text" enterKeyHint="send" maxLength={1500}
            placeholder="Вопрос по двигателю" autoComplete="off" value={question}
            onChange={(event) => setQuestion(event.target.value)} disabled={restoring}/>
          <button type="submit" className="garage-send" disabled={locked || dialog?.pending || !question.trim() || !sessionId}>Отправить</button>
        </form>
        {dialog?.diagnosis?.status === "anomaly" && !dialog.ticket &&
          <button className="garage-ticket-action" disabled={locked || dialog.pending} type="button"
            onClick={() => void act("ticket")}>Создать заявку</button>}
      </section>
      {dialog?.ticket && <TicketPreview key={dialog.ticket.id} profile={profile} dialogId={dialog.dialog_id}
        ticket={dialog.ticket} evidence={evidence} openSource={openSource}
        onChange={(ticket) => setDialog((current) => current?.dialog_id === dialog.dialog_id ? { ...current, ticket } : current)}/>}
    </section>
    {source && dialog && <SourcePage profile={profile} dialogId={dialog.dialog_id} source={source} back={closeSource}/>}
  </>;
}
