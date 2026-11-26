import { useReveal } from "./useReveal";
import { Icon } from "./Icon";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { VehiclePhoto } from "./VehiclePhoto";
import {
  api, categoryLabel, type Check, checkDate, type FleetSummary,
  outcome, post, type Profile, qualityLabel, scoreLabel, ticketStateLabel, urgencyLabel,
  type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";

import "./fleet.css";


const PAGE_SIZE = 12;
const shortDate = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/Moscow" });

function searchFields(v: Vehicle) {
  return [v.vehicle_id, v.garage_no, v.make, v.model, v.engine_model].filter((s): s is string => Boolean(s));
}

function normalize(value: string) {
  return value.toLocaleLowerCase("ru").replace(/[\s-]+/g, "");
}

function scoreSuggestion(value: string, query: string) {
  const text = normalize(value);
  if (text === query) return 0;
  if (text.startsWith(query)) return 1;
  if (text.includes(query)) return 2;
  // Allow one omitted or mistyped character in a multi-character prefix.
  if (query.length >= 3) {
    for (let i = 0; i < query.length; i++) {
      const rest = query.slice(0, i) + query.slice(i + 1);
      if (text.startsWith(rest) || (text.slice(0, i) + text.slice(i + 1)).startsWith(rest)) return 3;
    }
  }
  return Infinity;
}

function Trend({ checks }: { checks: Check[] }) {
  const recent = checks.slice(-5);
  const points = recent.map((check, i) => ({
    check,
    x: recent.length === 1 ? 50 : 4 + i * 92 / (recent.length - 1),
    y: check.model_conflict || check.status === "check_failed" || check.anomaly_score === null
      ? null : 100 - check.anomaly_score * 100,
  }));
  return <section className="register-trend" aria-label="Оценка отклонения">
    <h3>Оценка отклонения</h3>
    <div className="register-plot" aria-hidden="true">
      <div className="register-axis"><span>1,0</span><span>0,5</span><span>0</span></div>
      <div className="register-series">
        {points.map(({ x, y, check }, i) => {
          const prev = points[i-1];
          return <div key={check.session_id}>
            {prev && prev.y !== null && y !== null && prev.check.model_version === check.model_version &&
              <i className="register-line" style={{clipPath:
                `polygon(${prev.x}% ${prev.y}%, ${x}% ${y}%, ${x}% calc(${y}% + 2px), ${prev.x}% calc(${prev.y}% + 2px))`}}/>}
            <span className={y === null ? "register-gap" : "register-point"} data-quality={check.signal_quality}
              style={{left:x+"%",top:(y ?? 50)+"%"}}>{y === null ? "×" : ""}</span>
            <span className="register-date" style={{left:x+"%"}}>{shortDate.format(new Date(check.checked_at))}</span>
          </div>;
        })}
      </div>
    </div>
    {recent.some(c => c.signal_quality === "warning") && <p>◉ Запись с помехами</p>}
    {recent.some(c => c.status === "check_failed") && <p>× Пропуск записи</p>}
    {recent.some(c => c.model_conflict) && <p>× Ошибка модели исключена из сравнения</p>}
  </section>;
}
export function Fleet({ profile, summary, reload, openCheck }: {
  profile: Profile;
  summary: FleetSummary;
  reload: () => Promise<void>;
  openCheck: (vehicleId: string, sessionId: string) => void;
}) {
  const [vehicleId, setVehicleId] = useState("");
  const historyTitle = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (vehicleId && window.matchMedia("(max-width: 800px)").matches) historyTitle.current?.focus();
  }, [vehicleId]);
  const [status, setStatus] = useState({ normal: true, abnormal: true });
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const ledger = useReveal<HTMLElement>(String(status.normal) + String(status.abnormal));
  const [suggesting, setSuggesting] = useState(false);
  const [active, setActive] = useState(-1);

  const sentinel = useRef<HTMLDivElement>(null);


  const [history, setHistory] = useState<VehicleHistory>();
  const [reason, setReason] = useState("");
  const [approval, setApproval] = useState<"set" | "remove">();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadHistory, setLoadHistory] = useState(0);

  useEffect(() => {
    if (!vehicleId) return;
    const controller = new AbortController();
    api<VehicleHistory>(profile, vehiclePath(vehicleId), { signal: controller.signal })
      .then((detail) => { if (!controller.signal.aborted) setHistory(detail); })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [loadHistory, profile, vehicleId]);

  function selectVehicle(id: string) {
    if (vehicleId === id) return;
    setVehicleId(id);
    setHistory(undefined);
    setReason("");
    setApproval(undefined);
    setError("");
  }

  function reviewQuarantine(event: FormEvent) {
    event.preventDefault();
    if (reason.trim()) setApproval("set");
  }

  async function confirmQuarantine() {
    if (!approval || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(profile, vehiclePath(vehicleId) + "/quarantine",
        post({ reason: approval === "set" ? reason.trim() : null }));
      setApproval(undefined);
      setReason("");
      setLoadHistory((version) => version + 1);
      await reload();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const checks = history?.sessions.slice().sort((a, b) => Date.parse(a.checked_at) - Date.parse(b.checked_at));
  const query = normalize(search);
  const eligible = summary.vehicles.filter(v => v.category === "normal" ? status.normal : status.abnormal);
  const visible = eligible.filter(v => searchFields(v).some(value => normalize(value).includes(query)));
  const suggestions = suggesting && query ? [...new Set(eligible.flatMap(searchFields))]
    .map(value => ({value, score:scoreSuggestion(value, query)}))
    .filter(item => Number.isFinite(item.score))
    .sort((a,b) => a.score - b.score || a.value.length - b.value.length || a.value.localeCompare(b.value, "ru"))
    .slice(0,5) : [];
  function chooseSuggestion(value: string) {
    setSearch(value);
    setActive(-1);
    setSuggesting(false);
    setLimit(PAGE_SIZE);
  }
  const total = visible.length;
  useEffect(() => {
    const end = sentinel.current;
    if (!end || limit >= total) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        observer.disconnect();
        setLimit(limit + PAGE_SIZE);
      }
    }, {rootMargin: "0px 0px 64px"});
    observer.observe(end);
    return () => observer.disconnect();
  }, [limit, total, status, search]);
  const pageRows = visible.slice(0, limit);
  const selectedVisible = pageRows.some(vehicle => vehicle.vehicle_id === vehicleId);
  return <section className="garage-register" aria-labelledby="fleet-title">
    <header className="register-head">
      <h1 id="fleet-title">Парк</h1>
      <span className="register-total">{total} ТС</span>
    </header>
    <div className="register-tools">
      <div className="register-search">
        <Icon name="search"/>
        <input type="search" role="combobox" aria-label="Поиск в парке" placeholder="Номер, марка или двигатель"
          aria-autocomplete="list" aria-controls="fleet-suggestions" aria-expanded={suggestions.length > 0}
          aria-activedescendant={active >= 0 && suggestions[active] ? "fleet-option-" + active : undefined}
          autoComplete="off" value={search} onFocus={() => setSuggesting(true)} onBlur={() => setSuggesting(false)}
          onChange={e => {setSearch(e.target.value); setSuggesting(true); setActive(-1); setLimit(PAGE_SIZE);}}
          onKeyDown={e => {
            if (e.key === "Escape") { e.preventDefault(); setSuggesting(false); setActive(-1); }
            if (!suggestions.length) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              setActive(i => i < 0 ? (e.key === "ArrowDown" ? 0 : suggestions.length-1) :
                (i + (e.key === "ArrowDown" ? 1 : -1) + suggestions.length) % suggestions.length);
            }
            if (e.key === "Enter" && suggestions[active]) { e.preventDefault(); chooseSuggestion(suggestions[active].value); }
          }}/>
        <ul className="fleet-suggestions" id="fleet-suggestions" role="listbox" aria-label="Подсказки поиска" hidden={!suggestions.length}>
          {suggestions.map(({value}, i) => <li key={value} role="option" id={"fleet-option-" + i} aria-selected={i === active}
            onMouseDown={e => e.preventDefault()} onClick={() => chooseSuggestion(value)}>{value}</li>)}
        </ul>
      </div>
      <div className="status-checks" role="group" aria-label="Состояние машины">
        {(["normal", "abnormal"] as const).map(key => <label key={key}>
          <input type="checkbox" checked={status[key]} onChange={e => {
            setStatus({...status, [key]: e.target.checked}); setLimit(PAGE_SIZE);
          }}/>
          {key === "normal" ? "Норма" : "Не норма"}
        </label>)}
      </div>
    </div>
    <div className="register-layout" data-detail={selectedVisible}>
      <section ref={ledger} className="register-ledger" aria-label="Очередь машин">
        <div className="register-columns" aria-hidden="true"><span>Машина</span><span>Двигатель</span><span>Состояние</span><span/></div>
        {!visible.length && <p className="register-empty" role="status">{status.normal || status.abnormal ? "Машины по этому запросу не найдены." : "Выберите состояние машины."}</p>}
        <ul className="register-rows" id="register-rows">
          {pageRows.map((vehicle, index) => <li key={vehicle.vehicle_id}>{index >= PAGE_SIZE && index % PAGE_SIZE === 0 && <i className="batch-loader" aria-hidden="true"/>}
            <button type="button" className="register-row" disabled={busy} aria-pressed={vehicleId === vehicle.vehicle_id}
              ref={vehicleId === vehicle.vehicle_id ? opener : undefined} onClick={() => selectVehicle(vehicle.vehicle_id)}>
              <span className="register-id"><strong>{vehicle.vehicle_id}</strong><small>{vehicle.model || vehicle.make} · {vehicle.garage_no}</small></span>
              <span className="register-engine">{vehicle.engine_model}</span>
              <span className="register-state"><span className="register-tag" data-state={vehicle.category}>{categoryLabel[vehicle.category]}</span>
                {vehicle.reason && <small>{vehicle.reason}{vehicle.priority && <> · {urgencyLabel[vehicle.priority]}</>}</small>}</span>
              <span aria-hidden="true" className="register-arrow"><Icon name="diagonal"/></span>
            </button>
          </li>)}
        </ul>
        {visible.length > PAGE_SIZE && <div className="register-pagination" ref={sentinel}>
          <span role="status">{pageRows.length} из {total} ТС</span>
        </div>}
      </section>
      {selectedVisible && <section className="register-drawer" aria-labelledby="history-title">
        <div className="register-detailbar">
          <h2 tabIndex={-1} ref={historyTitle} id="history-title">История проверок</h2>
          <button type="button" className="register-close" aria-label="Вернуться к списку" disabled={busy}
            onClick={() => {selectVehicle("");opener.current?.focus();}}>×</button>
        </div>
        <div className="register-detailbody">
          <strong className="register-plate">{vehicleId}</strong>
          {!history && !error && <p role="status">Загружаем историю…</p>}
          {error && <p role="alert">{error}</p>}
          {history && checks && <>
            <p className="register-model">{history.vehicle.model || history.vehicle.make} · {history.vehicle.engine_model}</p>
            <VehiclePhoto model={history.vehicle.model} engine={history.vehicle.engine_model}/>
            <button type="button" className="register-primary" onClick={() => openCheck(vehicleId, history.vehicle.latest.session_id)}>Открыть последнюю проверку</button>
            {checks.length > 0 && <Trend checks={checks}/>}
            <ol className="register-events">
              {checks.slice().reverse().map(check => <li key={check.session_id}>
                <div><button className="register-session" type="button" onClick={() => openCheck(vehicleId, check.session_id)}>{check.session_id}</button>
                <time dateTime={check.checked_at}>{checkDate(check.checked_at)}</time></div>
                <p>{check.model_conflict ? "Ошибка модели" : outcome[check.status].title} · {qualityLabel[check.signal_quality]}</p>
                <small>{check.model_conflict || (check.status === "check_failed" ? "Повторить запись"
                  : `Оценка ${scoreLabel(check.anomaly_score)} · уверенность ${scoreLabel(check.confidence)}`)}</small>
              </li>)}
            </ol>
            <section className="register-detailblock"><h3>Заявки на дефектовку</h3>
              {history.tickets.length ? <ul>{history.tickets.map(ticket => <li key={ticket.id}>{ticket.external_id && <strong>{ticket.external_id} · </strong>}{ticketStateLabel[ticket.state]}
                <small>{ticket.session_id} · срочность {urgencyLabel[ticket.urgency].toLowerCase()}</small></li>)}</ul> : <p>Заявок пока нет.</p>}
            </section>
            {profile === "chief" && <section className="register-detailblock"><h3>Карантин</h3>
              {history.vehicle.category === "quarantine" ? <><p>{history.vehicle.reason}</p>
                <button className="register-secondary" type="button" disabled={busy || Boolean(approval)} onClick={() => setApproval("remove")}>Снять карантин</button></>
                : <form onSubmit={reviewQuarantine}><label>Причина карантина
                  <input value={reason} onChange={e => setReason(e.target.value)} required minLength={3} maxLength={400} disabled={busy || Boolean(approval)}/></label>
                  <button className="register-secondary" disabled={!reason.trim() || busy || Boolean(approval)}>Поместить в карантин</button></form>}
              {approval && <div className="register-confirm"><p>{approval === "set" ? reason.trim() : "Машина вернётся в очередь по последней проверке."}</p>
                <button type="button" className="register-primary" disabled={busy} onClick={() => void confirmQuarantine()}>{approval === "set" ? "Подтвердить карантин" : "Подтвердить снятие"}</button>
                <button type="button" className="register-secondary" disabled={busy} onClick={() => setApproval(undefined)}>Отмена</button>
              </div>}
            </section>}
          </>}
        </div>
      </section>}
    </div>
  </section>;
}
