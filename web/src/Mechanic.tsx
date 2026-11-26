import { ChatHistory } from "./ChatHistory";
import { Icon } from "./Icon";
import { type FormEvent, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  api, ApiError, type Check, checkDate, type Diagnosis, type Dialog, dialogPath, type Evidence, evidenceLabel,
  confidenceMinimum, outcome, post, type Profile, qualityLabel, scoreLabel, unusableDiagnosis,
  type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";
import { SourcePage } from "./SourcePage";
import { SourcePreview } from "./SourcePreview";
import { VehiclePhoto } from "./VehiclePhoto";
import { TicketPreview } from "./TicketPreview";
import { ChatTurn, ChatWait } from "./ChatTurn";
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
  const [showMachine, setShowMachine] = useState(false);
  const logPane = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    const pane = logPane.current;
    if (pane && follow.current) pane.scrollTop = pane.scrollHeight;
  }, [dialog?.dialog_id, dialog?.messages.length, dialog?.pending, outgoing]);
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

  function restore(id: string) {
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

  function choose(vid: string, sid: string, force = false) {
    if (!force && vid === vehicleId && sid === sessionId && dialog) return;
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
    follow.current = true;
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
    if (endpoint === "messages" && text) {
      setOutgoing(text); setQuestion(""); follow.current = true;
    }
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

    } catch (failure) {
      if (signal.aborted) return;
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
      <div className="conversation-desk">
      <ChatHistory profile={profile} disabled={locked} currentId={dialog?.dialog_id} version={dialog?.version}
        start={() => {choose(vehicleId, sessionId, true); setShowMachine(false); composer.current?.focus();}}
        open={id => {choose(vehicleId, sessionId, true); setShowMachine(false); restore(id);}}/>
      <header className="thread-heading">
        <div><h1>Чат с механиком</h1><p><span>{context?.engine_model}</span> · {vehicleId} · {sessionId}</p></div>
        <button className="machine-toggle" aria-expanded={showMachine} aria-controls="thread-machine" onClick={() => setShowMachine(!showMachine)}><Icon name="fleet"/>{showMachine ? "Закрыть" : "Выбрать машину"}<Icon name="down"/></button>
      </header>
      <aside className={"thread-machine" + (showMachine ? " is-open" : "")} id="thread-machine">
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
          <header><h2 id="context-title">Выбор машины</h2>{sessionId && <span>{sessionId}</span>}</header>
          <label className="garage-field">Поиск машины
            <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)}
              placeholder="Введите номер" disabled={locked}/>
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
        </section>
      </aside>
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
            </ChatTurn>)}
          {outgoing && <ChatTurn user animate key="outgoing"><p>{outgoing}</p></ChatTurn>}
          {(restoring || busy || dialog?.pending) && <ChatWait label={restoring ? "Восстанавливаю диалог" : outgoing || dialog?.pending ? "Ищу в руководствах" : "Выполняю запрос"}/>}
          {error && <p className="garage-error" role="alert">{error}</p>}
          {dialog?.diagnosis?.status === "anomaly" && !unusableDiagnosis(dialog.diagnosis) && !dialog.ticket &&
            <button className="garage-ticket-action" disabled={locked || dialog.pending} onClick={() => void act("ticket")}>Создать заявку</button>}
        </div>
        </div>
        <div className="thread-footer">
          <form className="thread-composer" onSubmit={ask}>
            <textarea id="question" ref={composer} rows={2} aria-label="Вопрос механику" maxLength={1500}
              placeholder="Спросите о двигателе…" value={question} onChange={e => setQuestion(e.target.value)} disabled={restoring}
              onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault(); if (!locked && !dialog?.pending) e.currentTarget.form?.requestSubmit();
              } }}/>
            <div className="composer-tools"><button type="button" className="diagnose-shortcut" title="Показать результат проверки выбранной записи двигателя"
              disabled={locked || dialog?.pending || !sessionId} onClick={() => { follow.current = true; void act("diagnose"); }}><Icon name="pulse"/>Проверить звук двигателя</button>
              <button type="submit" className="chat-send" aria-label="Отправить" disabled={locked || dialog?.pending || !question.trim() || !sessionId}>↑</button></div>
          </form>
        </div>
      </section>
      </div>
      {dialog?.ticket && !(dialog.diagnosis && unusableDiagnosis(dialog.diagnosis))
        && <TicketPreview key={`${dialog.ticket.id}:${dialog.ticket.version}`} profile={profile}
        dialogId={dialog.dialog_id} dialogVersion={dialog.version} warning={dialog.diagnosis?.signal_quality === "warning"}
        confirmationDisabled={locked || Boolean(dialog.pending) || dialog.diagnosis?.status !== "anomaly"
          || Boolean(unusableDiagnosis(dialog.diagnosis))}
        ticket={dialog.ticket} evidence={evidence} openSource={openSource} onRefresh={() => void act("ticket")}
        onChange={(ticket) => setDialog((current) => current?.dialog_id === dialog.dialog_id ? { ...current, ticket } : current)}/>}
    </section>
    {source && dialog && <SourcePage profile={profile} dialogId={dialog.dialog_id} source={source} back={closeSource}/>}
  </>;
}
