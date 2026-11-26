import { useId, useLayoutEffect, useRef, useState } from "react";
import { checkDate, outcome, type Check, type Vehicle } from "./api";
import { Icon } from "./Icon";
import { normalize, searchFields } from "./vehicleSearch";
import "./machine-picker.css";

const shortDate = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit", month: "2-digit", year: "numeric", timeZone: "Europe/Moscow",
});

type Props = {
  vehicles: Vehicle[];
  vehicle?: Vehicle;
  vehicleId: string;
  sessionId: string;
  checks: Pick<Check, "session_id" | "checked_at" | "status">[];
  locked: boolean;
  choose: (vehicleId: string, sessionId: string) => void;
};

export function MachinePicker({ vehicles, vehicle, vehicleId, sessionId, checks, locked, choose }: Props) {
  const [mode, setMode] = useState<"vehicle" | "check" | null>(null);
  const [filter, setFilter] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLUListElement>(null);
  const dialogId = useId();
  const titleId = useId();
  const currentCheck = checks.find(check => check.session_id === sessionId);
  const query = normalize(filter);
  const matches = mode === "vehicle" ? vehicles.filter(item =>
    !query || searchFields(item).some(value => normalize(value).includes(query))) : [];
  const currentIndex = query ? -1 : matches.findIndex(item => item.vehicle_id === vehicleId);
  if (currentIndex > 0) matches.unshift(...matches.splice(currentIndex, 1));

  useLayoutEffect(() => {
    if (!mode || !dialog.current || dialog.current.open) return;
    dialog.current.showModal();
    if (mode === "vehicle" && window.matchMedia("(pointer: fine)").matches) search.current?.focus();
  }, [mode]);

  function open(next: "vehicle" | "check") {
    setFilter("");
    setMode(next);
  }

  function pickVehicle(item: Vehicle) {
    if (item.vehicle_id !== vehicleId) choose(item.vehicle_id, item.latest.session_id);
    dialog.current?.close();
  }

  return <>
    <div className="machine-context">
      <button type="button" className="machine-trigger" disabled={locked || !vehicles.length}
        aria-label={vehicleId ? "Сменить машину: " + vehicleId : "Выбрать машину"}
        aria-haspopup="dialog" aria-expanded={mode === "vehicle"} aria-controls={dialogId}
        onClick={() => open("vehicle")}>
        <Icon name="fleet"/>
        <span><strong>{vehicleId || "Выбрать машину"}</strong>{vehicle && <small>{vehicle.engine_model}</small>}</span>
        <Icon name="down"/>
      </button>
      <button type="button" className="machine-trigger" disabled={locked || !checks.length}
        aria-label={"Дата проверки" + (currentCheck ? ": " + checkDate(currentCheck.checked_at) : "")}
        aria-haspopup="dialog" aria-expanded={mode === "check"} aria-controls={dialogId}
        onClick={() => open("check")}>
        <Icon name="calendar"/>
        <span><small>Проверка</small><strong>{currentCheck ? shortDate.format(new Date(currentCheck.checked_at)) : sessionId || "—"}</strong></span>
        <Icon name="down"/>
      </button>
    </div>
    <dialog ref={dialog} id={dialogId} aria-labelledby={titleId} className="machine-picker"
      onClose={() => setMode(null)} onClick={event => {
        if (event.target === event.currentTarget) event.currentTarget.close();
      }}>
      {mode && <div className="machine-picker-body">
        <div className="machine-picker-heading">
          <div>
            <h2 id={titleId}>{mode === "vehicle" ? "Выбрать машину" : "Выбрать проверку"}</h2>
            {mode === "check" && <p>{vehicleId}{vehicle && " · " + vehicle.display_model}</p>}
          </div>
          <button type="button" className="machine-picker-close" aria-label="Закрыть"
            onClick={() => dialog.current?.close()}><Icon name="close"/></button>
        </div>
        {mode === "vehicle" ? <>
          <div className="machine-picker-search">
            <Icon name="search"/>
            <input ref={search} type="search" aria-label="Поиск машины" placeholder="Номер, гараж или двигатель"
              value={filter} onChange={event => {
                setFilter(event.target.value);
                if (results.current) results.current.scrollTop = 0;
              }} onKeyDown={event => {
                if (event.nativeEvent.isComposing) return;
                if (event.key === "ArrowDown" && matches.length) {
                  event.preventDefault();
                  results.current?.querySelector("button")?.focus();
                }
                if (event.key === "Enter" && matches.length === 1) pickVehicle(matches[0]);
              }}/>
          </div>
          {matches.length ? <ul ref={results} className="machine-picker-list" aria-label="Машины">
            {matches.map(item => <li key={item.vehicle_id}>
              <button type="button" className="machine-picker-row" aria-current={item.vehicle_id === vehicleId || undefined}
                onClick={() => pickVehicle(item)}>
                <span className="machine-picker-emblem"><Icon name="fleet"/></span>
                <span><strong>{item.vehicle_id} <small>Гараж {item.garage_no}</small></strong>
                  <span className="machine-picker-meta">{item.display_model || item.make} · {item.engine_model}</span></span>
                {item.vehicle_id === vehicleId && <Icon name="check"/>}
              </button>
            </li>)}
          </ul> : <p role="status" className="machine-picker-empty">Машины не найдены</p>}
        </> : <ul className="machine-picker-list" aria-label="Проверки">
          {checks.map(check => <li key={check.session_id}>
            <button type="button" className="machine-picker-row" aria-current={check.session_id === sessionId || undefined}
              onClick={() => {
                if (check.session_id !== sessionId) choose(vehicleId, check.session_id);
                dialog.current?.close();
              }}>
              <span className="machine-picker-emblem"><Icon name="calendar"/></span>
              <span><strong>{checkDate(check.checked_at)}</strong>
                <span className="machine-picker-meta">{outcome[check.status].title} · {check.session_id}</span></span>
              {check.session_id === sessionId && <Icon name="check"/>}
            </button>
          </li>)}
        </ul>}
      </div>}
    </dialog>
  </>;
}
