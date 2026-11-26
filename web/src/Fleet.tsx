import { type FormEvent, useEffect, useState } from "react";
import { VehiclePhoto } from "./VehiclePhoto";
import {
  api, categoryLabel, type Category, type Check, checkDate, type FleetSummary,
  outcome, post, type Profile, qualityLabel, scoreLabel, ticketStateLabel, urgencyLabel,
  type VehicleHistory, vehiclePath,
} from "./api";

const categoryIcon: Record<Category, string> = { normal: "✓", attention: "!", quarantine: "■" };
const categories: Category[] = ["normal", "attention", "quarantine"];
const shortDate = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/Moscow" });

function Trend({ checks }: { checks: Check[] }) {
  const recent = checks.slice(-5);
  const width = 100 / (recent.length + 1);
  const points = recent.map((check, index) => ({
    x: (index + 1) * width,
    y: check.status === "check_failed" || check.anomaly_score === null ? null : 100 * (1 - check.anomaly_score),
    check,
  }));
  return <section className="trend" aria-labelledby="trend-heading">
    <h3 id="trend-heading">Оценка отклонения</h3>
    <p className="muted">Изменение оценки модели по сопоставимым записям.</p>
    <div className="chart" aria-hidden="true">
      <div className="chart-axis"><span>1,0</span><span>0,5</span><span>0</span></div>
      <div className="chart-bands"/>
      {points.map((point) => <span key={point.check.session_id}
        className="chart-date" style={{ left: point.x + "%" }}>{shortDate.format(new Date(point.check.checked_at))}</span>)}
      {points.slice(1).map((point, index) => {
        const previous = points[index];
        if (point.y === null || previous.y === null || point.check.model_version !== previous.check.model_version) return null;
        const start = `${previous.x}% ${previous.y}%`;
        const end = `${point.x}% ${point.y}%`;
        const bottomEnd = `${point.x}% calc(${point.y}% + 2px)`;
        const bottomStart = `${previous.x}% calc(${previous.y}% + 2px)`;
        return <span key={point.check.session_id} className="chart-line"
          style={{ clipPath: `polygon(${start}, ${end}, ${bottomEnd}, ${bottomStart})` }}/>;
      })}
      {points.map(({ x, y, check }) => y === null
        ? <span key={check.session_id} className="chart-gap" style={{ left: x + "%" }}>×</span>
        : <span key={check.session_id} className={`chart-dot quality-${check.signal_quality}`}
          style={{ left: x + "%", top: y + "%" }}/>)}
    </div>
    {recent.some((check) => check.signal_quality === "warning") &&
      <p className="chart-legend"><span aria-hidden="true">◉</span> Запись с помехами</p>}
    {recent.some((check) => check.status === "check_failed") &&
      <p className="chart-legend"><span aria-hidden="true">×</span> Пропуск · повторить запись</p>}
  </section>;
}

export function Fleet({ profile, summary, reload, openCheck }: {
  profile: Profile;
  summary: FleetSummary;
  reload: () => Promise<void>;
  openCheck: (vehicleId: string, sessionId: string) => void;
}) {
  const [vehicleId, setVehicleId] = useState("");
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
  return <section aria-labelledby="fleet-title">
    <div className="page-heading"><h1 id="fleet-title">Парк</h1></div>
    <div className="fleet-counts" aria-label="Сводка парка">
      {categories.map((category) => <div className={`panel fleet-count count-${category}`} key={category}
        aria-label={category === "quarantine" ? "В карантине" : categoryLabel[category]}>
        <span className="count-icon" aria-hidden="true">{categoryIcon[category]}</span>
        <strong>{summary.counts[category]}</strong><span>{categoryLabel[category]}</span>
      </div>)}
    </div>
    <div className="fleet-layout">
      <section className="panel fleet-list" aria-labelledby="fleet-list-title">
        <h2 id="fleet-list-title">Очередь машин</h2>
        <ul>
          {summary.vehicles.map((vehicle) =>
            <li key={vehicle.vehicle_id}>
              <button type="button" className="vehicle-row" aria-pressed={vehicleId === vehicle.vehicle_id}
                disabled={busy} onClick={() => selectVehicle(vehicle.vehicle_id)}>
                <div><strong>{vehicle.vehicle_id}</strong><span>{vehicle.garage_no} · {vehicle.model || vehicle.make} · {vehicle.engine_model}</span></div>
                <span className={`status-badge badge-${vehicle.category}`}>
                  {categoryLabel[vehicle.category]}</span>
                <span className="row-reason">{vehicle.reason}
                  {vehicle.priority && <> · срочность {urgencyLabel[vehicle.priority].toLowerCase()}</>}</span>
              </button>
            </li>)}
        </ul>
      </section>
      {vehicleId && <section className="panel history-panel" aria-labelledby="history-title">
        <div className="section-header"><h2 id="history-title">История проверок</h2><strong>{vehicleId}</strong></div>
        {history && <VehiclePhoto model={history.vehicle.model}/>}
        {!history && !error && <p role="status">Загружаем историю…</p>}
        {error && <p className="error" role="alert">{error}</p>}
        {history && checks && <>
          <p className="context-label">{history.vehicle.display_model} · {history.vehicle.engine_model}</p>
          <button className="primary open-check" type="button"
            onClick={() => openCheck(vehicleId, history.vehicle.latest.session_id)}>Открыть последнюю проверку</button>
          {checks.length > 0 && <Trend checks={checks}/>}
          <ol className="history-list">
            {checks.slice().reverse().map((check) =>
              <li key={check.session_id}>
                <button type="button" className="text-button"
                  onClick={() => openCheck(vehicleId, check.session_id)}>{check.session_id}</button>
                <div><time dateTime={check.checked_at}>{checkDate(check.checked_at)}</time>
                  <p>{outcome[check.status].title} · {qualityLabel[check.signal_quality]}</p>
                  {check.status !== "check_failed" && <p>Оценка {scoreLabel(check.anomaly_score)} ·
                    уверенность {scoreLabel(check.confidence)}</p>}
                  {check.status === "check_failed" && <p>Повторить запись</p>}
                </div>
              </li>)}
          </ol>
          <h3>Заявки на дефектовку</h3>
          {history.tickets.length ? <ul className="issued-tickets">
            {history.tickets.map((ticket) => <li key={ticket.id}>
              {ticket.external_id && <strong>{ticket.external_id} · </strong>}{ticketStateLabel[ticket.state]}
              <span>{ticket.session_id} · срочность {urgencyLabel[ticket.urgency].toLowerCase()}</span>
            </li>)}
          </ul> : <p className="muted">Заявок пока нет.</p>}
          {profile === "chief" && <div className="quarantine-control">
            <h3>Карантин</h3>
            {history.vehicle.category === "quarantine" ? <>
              <p>{history.vehicle.reason}</p>
              <button type="button" className="secondary" disabled={busy || Boolean(approval)}
                onClick={() => setApproval("remove")}>Снять карантин</button>
            </> : <form onSubmit={reviewQuarantine}>
              <label>Причина карантина
                <input type="text" value={reason} onChange={(event) => setReason(event.target.value)}
                  required minLength={3} maxLength={400} disabled={busy || Boolean(approval)}/>
              </label>
              <button type="submit" className="secondary" disabled={!reason.trim() || busy || Boolean(approval)}>
                Поместить в карантин
              </button>
            </form>}
            {approval && <div className="quarantine-approval">
              <p>{approval === "set" ? reason.trim() : "Машина вернётся в очередь по последней проверке."}</p>
              <button type="button" className="primary" disabled={busy} onClick={() => void confirmQuarantine()}>
                {approval === "set" ? "Подтвердить карантин" : "Подтвердить снятие"}
              </button>
              <button type="button" className="text-button" disabled={busy}
                onClick={() => setApproval(undefined)}>Отмена</button>
            </div>}
          </div>}
        </>}
      </section>}
    </div>
  </section>;
}
