import { useReveal } from "./useReveal";
import { Icon } from "./Icon";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { VehiclePhoto } from "./VehiclePhoto";
import {
  api, categoryLabel, type Category, type Check, checkDate, type FleetSummary,
  outcome, post, type Profile, qualityLabel, scoreLabel, ticketStateLabel, urgencyLabel,
  type VehicleHistory, vehiclePath,
} from "./api";

import "./fleet.css";

const categories: Category[] = ["attention", "quarantine", "normal"];
const PAGE_SIZE = 12;
const shortDate = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/Moscow" });

function Trend({ checks }: { checks: Check[] }) {
  const recent = checks.slice(-5);
  const points = recent.map((check, i) => ({
    check,
    x: recent.length === 1 ? 50 : 4 + i * 92 / (recent.length - 1),
    y: check.status === "check_failed" || check.anomaly_score === null ? null : 100 - check.anomaly_score * 100,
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
  const [categoryFilter, setCategoryFilter] = useState<Category>();
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const ledger = useReveal<HTMLElement>(categoryFilter);
  const [make, setMake] = useState("");
  const [engine, setEngine] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const sentinel = useRef<HTMLDivElement>(null);

  function filterByCategory(category?: Category) {
    if (category === categoryFilter) return;
    setCategoryFilter(category);
    setLimit(PAGE_SIZE);
  }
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
  const query = search.trim().toLocaleLowerCase("ru");
  const makes = [...new Set(summary.vehicles.map(v => v.make))].filter(Boolean).sort();
  const engines = [...new Set(summary.vehicles.filter(v => !make || v.make === make).map(v => v.engine_model))].filter(Boolean).sort();
  const matches = summary.vehicles.filter((vehicle) =>
    (!make || vehicle.make === make) && (!engine || vehicle.engine_model === engine) &&
    [vehicle.vehicle_id, vehicle.garage_no, vehicle.model, vehicle.make, vehicle.engine_model]
      .some((value) => value?.toLocaleLowerCase("ru").includes(query)));
  const visible = matches.filter(v => !categoryFilter || v.category === categoryFilter);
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
  }, [limit, total, make, engine, categoryFilter, search]);
  const pageRows = visible.slice(0, limit);
  const selectedVisible = pageRows.some(vehicle => vehicle.vehicle_id === vehicleId);
  return <section className="garage-register" aria-labelledby="fleet-title">
    <header className="register-head">
      <h1 id="fleet-title">Парк</h1>
      <span className="register-total">{total} ТС</span>
    </header>
    <div className="register-tools">
      <div className="register-filters" role="group" aria-label="Сводка парка">
        <button type="button" aria-pressed={!categoryFilter} onClick={() => filterByCategory(undefined)}>Все</button>
        {categories.map(category => <button type="button" key={category} aria-label={category === "quarantine" ? "В карантине" : categoryLabel[category]}
          aria-pressed={categoryFilter === category} onClick={() => filterByCategory(categoryFilter === category ? undefined : category)}>
          {categoryLabel[category]}<span>{matches.filter(v => v.category === category).length}</span>
        </button>)}
      </div>
      <label className="register-search">
        <Icon name="search"/>
        <input type="search" aria-label="Поиск в парке" placeholder="Поиск в парке" value={search}
          onChange={e => { setSearch(e.target.value); setLimit(PAGE_SIZE); }}/>
      </label>
      <button className="more-filters" aria-expanded={filtersOpen} aria-controls="vehicle-filters" onClick={() => setFiltersOpen(!filtersOpen)}>Фильтры{(make || engine) && <b>{Number(Boolean(make)) + Number(Boolean(engine))}</b>}<Icon name="down"/></button>
      <div id="vehicle-filters" className="vehicle-filters" hidden={!filtersOpen}>
        <label>Марка<select aria-label="Марка" value={make} onChange={e => {setMake(e.target.value); setEngine(""); setLimit(PAGE_SIZE);}}>
          <option value="">Все марки</option>{makes.map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>Двигатель<select aria-label="Двигатель" value={engine} onChange={e => {setEngine(e.target.value); setLimit(PAGE_SIZE);}}>
          <option value="">Все двигатели</option>{engines.map(value => <option key={value}>{value}</option>)}
        </select></label>
        {(make || engine) && <button onClick={() => {setMake(""); setEngine(""); setLimit(PAGE_SIZE);}}>Сбросить марку и двигатель</button>}
      </div>
    </div>
    <div className="register-layout" data-detail={selectedVisible}>
      <section ref={ledger} className="register-ledger" aria-label="Очередь машин">
        <div className="register-columns" aria-hidden="true"><span>Машина</span><span>Двигатель</span><span>Состояние</span><span/></div>
        {!visible.length && <p className="register-empty" role="status">Машины по этому запросу не найдены.</p>}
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
                <p>{outcome[check.status].title} · {qualityLabel[check.signal_quality]}</p>
                <small>{check.status === "check_failed" ? "Повторить запись" : `Оценка ${scoreLabel(check.anomaly_score)} · уверенность ${scoreLabel(check.confidence)}`}</small>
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
