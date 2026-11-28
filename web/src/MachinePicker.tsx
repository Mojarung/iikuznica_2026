import { useRef, useState } from "react";
import { checkDate, outcome, type Check, type Vehicle } from "./api";
import { Icon } from "./Icon";
import { normalize, vehicleMatchesQuery } from "./vehicleSearch";
import { VehiclePlate } from "./VehiclePlate";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

const shortDate = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit", month: "2-digit", year: "2-digit", timeZone: "Europe/Moscow",
});
const shortTime = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow",
});

export function VehiclePicker({ vehicles, vehicleId, locked, choose }: {
  vehicles: Vehicle[]; vehicleId: string; locked: boolean; choose: (vehicle: Vehicle) => void;
}) {
  const [vehicleOpen, setVehicleOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const vehicleTitle = useRef<HTMLHeadingElement>(null);
  const results = useRef<HTMLUListElement>(null);
  const vehicleTrigger = useRef<HTMLButtonElement>(null);
  const query = normalize(filter);
  const matches = vehicles.filter(item => !query || vehicleMatchesQuery(item, query));
  const currentIndex = query ? -1 : matches.findIndex(item => item.vehicle_id === vehicleId);
  if (currentIndex > 0) matches.unshift(...matches.splice(currentIndex, 1));
  function pickVehicle(item: Vehicle) {
    if (item.vehicle_id !== vehicleId) choose(item);
    setVehicleOpen(false);
  }

  return <Dialog open={vehicleOpen} onOpenChange={open => { if (open) setFilter(""); setVehicleOpen(open); }}>
      <DialogTrigger render={<Button ref={vehicleTrigger} variant="outline" className="vehicle-trigger"
        disabled={locked || !vehicles.length} aria-label={vehicleId ? "Сменить машину: " + vehicleId : "Выбрать машину"} />}>
        <span className="vehicle-trigger-body">
          {vehicleId && <span className="vehicle-trigger-label">Текущая машина</span>}
          {vehicleId ? <VehiclePlate key={vehicleId} value={vehicleId}/> : <strong>Выбрать машину</strong>}
        </span>
        <Icon name="down"/>
      </DialogTrigger>
      <DialogContent className="picker-dialog" initialFocus={interaction => interaction === "touch" ? vehicleTitle.current : search.current}
        finalFocus={vehicleTrigger}>
        <DialogTitle ref={vehicleTitle} tabIndex={-1}>Выбрать машину</DialogTitle>
        <DialogDescription>Введите госномер, гаражный номер или двигатель и выберите машину из списка.</DialogDescription>
        <div className="picker-search">
          <Icon name="search"/>
          <Input ref={search} type="search" aria-label="Поиск машины" placeholder="Номер, гараж или двигатель" value={filter}
            onChange={event => { setFilter(event.target.value); if (results.current) results.current.scrollTop = 0; }}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === "ArrowDown" && matches.length) {
                event.preventDefault();
                results.current?.querySelector("button")?.focus();
              }
              if (event.key === "Enter" && matches.length === 1) pickVehicle(matches[0]);
            }} />
        </div>
        {matches.length ? <ul ref={results} className="picker-results" aria-label="Машины">
          {matches.map(item => <li key={item.vehicle_id}>
            <Button variant="ghost" className="picker-row" aria-current={item.vehicle_id === vehicleId || undefined}
              onClick={() => pickVehicle(item)}>
              <span><VehiclePlate value={item.vehicle_id}/><small>Гараж {item.garage_no} · {item.display_model || item.make} · {item.engine_model}</small></span>
              {item.vehicle_id === vehicleId && <Icon name="check"/>}
            </Button>
          </li>)}
        </ul> : <div className="picker-empty"><p role="status" className="muted">По этому запросу машины не найдены.</p>
          <Button variant="outline" onClick={() => { setFilter(""); search.current?.focus(); }}>Показать все машины</Button></div>}
      </DialogContent>
    </Dialog>;
}

export function CheckPicker({ vehicle, vehicleId, sessionId, checks, locked, choose }: {
  vehicle?: Vehicle; vehicleId: string; sessionId: string; locked: boolean;
  checks: Pick<Check, "session_id" | "checked_at" | "status">[]; choose: (sessionId: string) => void;
}) {
  const [checkOpen, setCheckOpen] = useState(false);
  const checkTrigger = useRef<HTMLButtonElement>(null);
  const currentCheck = checks.find(check => check.session_id === sessionId);
  const selectedDate = currentCheck ? new Date(currentCheck.checked_at) : undefined;

  return <Dialog open={checkOpen} onOpenChange={setCheckOpen}>
      <DialogTrigger render={<Button ref={checkTrigger} variant="outline" className="machine-trigger"
        disabled={locked || !checks.length}
        aria-label={"Дата проверки" + (currentCheck ? ": " + checkDate(currentCheck.checked_at) + ", " + sessionId : "")} />}>
        <Icon name="calendar"/>
        {selectedDate && currentCheck ? <time className="machine-trigger-value" dateTime={currentCheck.checked_at}>
          <strong>{shortDate.format(selectedDate)}</strong>
          <small>{shortTime.format(selectedDate)} МСК</small>
        </time> : <strong>{sessionId || "Нет записей"}</strong>}
        <Icon name="down"/>
      </DialogTrigger>
      <DialogContent className="picker-dialog" finalFocus={checkTrigger}>
        <DialogTitle>Выбрать проверку</DialogTitle>
        <div className="picker-recording-context">
          <VehiclePlate value={vehicleId}/>
          {vehicle && <span>{vehicle.engine_model}</span>}
        </div>
        <DialogDescription>Выберите дату и время записи. Для другой записи откроется новый чат.</DialogDescription>
        <ul className="picker-results" aria-label="Проверки">
          {checks.map(check => <li key={check.session_id}>
            <Button variant="ghost" className="picker-row" aria-current={check.session_id === sessionId || undefined}
              onClick={() => {
                if (check.session_id !== sessionId) choose(check.session_id);
                setCheckOpen(false);
              }}>
              <span><strong>{checkDate(check.checked_at)}</strong><small>{outcome[check.status].title} · {check.session_id}</small></span>
              {check.session_id === sessionId && <Icon name="check"/>}
            </Button>
          </li>)}
        </ul>
      </DialogContent>
    </Dialog>;
}
