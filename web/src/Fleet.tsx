import { type FormEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUpRight, ChevronRight, Search } from "lucide-react";
import { CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts";
import { VehiclePhoto } from "./VehiclePhoto";
import { normalize, normalizePlate, russianPlateParts, searchFields, vehicleMatchesQuery } from "./vehicleSearch";
import { VehiclePlate } from "./VehiclePlate";
import {
  api, categoryLabel, type Category, type Check, checkDate, type FleetSummary,
  outcome, post, type Profile, qualityLabel, scorePoints, soundScoreHelp, ticketStateLabel, unusableDiagnosis, urgencyLabel,
  type Vehicle, type VehicleHistory, vehiclePath,
} from "./api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChartContainer, type ChartConfig } from "@/components/ui/chart";
import { Combobox, ComboboxContent, ComboboxInput, ComboboxItem, ComboboxList } from "@/components/ui/combobox";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/lib/useMediaQuery";
import "./fleet.css";

const PAGE_SIZE = 12;
const categories = ["normal", "attention", "quarantine"] as const;
const shortDate = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/Moscow" });

function scoreSuggestion(value: string, query: string) {
  const plate = Boolean(russianPlateParts(value));
  const text = plate ? normalizePlate(value) : normalize(value);
  if (plate) query = normalizePlate(query);
  if (text === query) return 0;
  if (text.startsWith(query)) return 1;
  if (text.includes(query)) return 2;
  if (query.length >= 3) {
    for (let i = 0; i < query.length; i++) {
      const rest = query.slice(0, i) + query.slice(i + 1);
      if (text.startsWith(rest) || (text.slice(0, i) + text.slice(i + 1)).startsWith(rest)) return 3;
    }
  }
  return Infinity;
}

const chartConfig = { score: { label: "Отклонение звука", color: "var(--chart-line)" } } satisfies ChartConfig;

function Trend({ checks }: { checks: Check[] }) {
  const recent = checks.slice(-5);
  let segment = 0;
  const points = recent.map((check, i) => {
    if (i > 0 && recent[i - 1].model_version !== check.model_version) segment++;
    const score = unusableDiagnosis(check) ? null : check.anomaly_score;
    return { session: check.session_id, date: shortDate.format(new Date(check.checked_at)), segment, score, quality: check.signal_quality };
  });
  const latest = points.at(-1);
  const previous = points.at(-2);
  const hasScores = points.some(point => point.score !== null);
  const canCompare = latest && previous && latest.segment === previous.segment && latest.score !== null && previous.score !== null;
  return <section className="register-trend" aria-labelledby="fleet-trend-title">
    <h3 id="fleet-trend-title">Как менялся звук двигателя</h3>
    <p>Каждая точка — одна проверка. {soundScoreHelp}</p>
    {latest?.score != null && <p className="trend-summary">
      {canCompare && <span>Предыдущая проверка — {scorePoints(previous.score!)} из 100. </span>}
      <strong>Последняя — {scorePoints(latest.score)} из 100 баллов.</strong>
    </p>}
    {latest?.score === null && <p className="trend-summary">Для последней проверки нет оценки звука. Причина указана ниже в списке.</p>}
    {hasScores && <ChartContainer config={chartConfig} className="trend-chart" aria-label="Отклонение звука в баллах от 0 до 100 по датам проверок">
      <LineChart data={points} accessibilityLayer margin={{ top: 12, right: 12, bottom: 2, left: 2 }}>
        <CartesianGrid vertical={false} stroke="var(--line)" />
        <XAxis dataKey="date" tick={{ fill: "var(--muted-ink)", fontSize: 12 }} tickLine={false} axisLine={false} minTickGap={16} />
        <YAxis width={32} domain={[0, 1]} ticks={[0, 0.5, 1]} tick={{ fill: "var(--muted-ink)", fontSize: 12 }} tickLine={false} axisLine={false}
          tickFormatter={scorePoints} />
        {Array.from({ length: segment + 1 }, (_, index) =>
          <Line key={index} dataKey={point => point.segment === index ? point.score : null} name="Отклонение звука"
            type="linear" stroke="var(--color-score)" strokeWidth={2} connectNulls={false} isAnimationActive={false}
            dot={({ cx, cy, payload }) => typeof cx === "number" && typeof cy === "number"
              ? <circle key={payload.session} cx={cx} cy={cy} r={payload.quality === "warning" ? 5 : 4} fill={payload.quality === "warning" ? "var(--card)" : "var(--color-score)"}
                  stroke={payload.quality === "warning" ? "var(--warning)" : "var(--card)"} strokeWidth={2} />
              : null} />)}
      </LineChart>
    </ChartContainer>}
    {points.some(point => point.score !== null && point.quality === "warning") && <p>Пустой кружок — запись с помехами.</p>}
    {hasScores && points.some(point => point.score === null) && <p>Пропуск в линии — проверка без пригодной оценки.</p>}
    {hasScores && segment > 0 && <p>Проверки разных версий программы показаны отдельными линиями.</p>}
  </section>;
}

function FleetSearch({ search, onChange, eligible }: { search: string; onChange: (value: string) => void; eligible: Vehicle[] }) {
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const query = normalize(search);
  const items = query ? [...new Set(eligible.flatMap(searchFields))]
    .map(value => ({ value, score: scoreSuggestion(value, query) }))
    .filter(item => Number.isFinite(item.score))
    .sort((a, b) => a.score - b.score || a.value.length - b.value.length || a.value.localeCompare(b.value, "ru"))
    .slice(0, 5).map(item => item.value) : [];
  return <div className="register-search">
    <Search aria-hidden="true"/>
    <Combobox modal={false} open={suggestionsOpen && items.length > 0} onOpenChange={setSuggestionsOpen}
      items={items} filter={null} value={null} inputValue={search}
      onInputValueChange={(value, details) => { if (details.reason === "input-change") onChange(value); }}
      onValueChange={value => { if (value !== null) onChange(value); }}>
      <ComboboxInput className="register-search-input" aria-label="Поиск в парке" placeholder="Номер, гараж или двигатель" showTrigger={false} />
      <ComboboxContent>
        <ComboboxList>{item => <ComboboxItem key={item} value={item}>{item}</ComboboxItem>}</ComboboxList>
      </ComboboxContent>
    </Combobox>
    {search && <Button variant="ghost" size="sm" className="register-clear" onClick={() => onChange("")}>Очистить поиск</Button>}
  </div>;
}

export function Fleet({ profile, summary, reload, openCheck, active }: {
  profile: Profile;
  summary: FleetSummary;
  reload: () => Promise<void>;
  openCheck: (vehicleId: string, sessionId: string) => void;
  active: boolean;
}) {
  const wide = useMediaQuery("(min-width: 1050px)");
  const [vehicleId, setVehicleId] = useState("");
  const [category, setCategory] = useState<Category | "all">("all");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [history, setHistory] = useState<VehicleHistory>();
  const [reason, setReason] = useState("");
  const [approval, setApproval] = useState<"set" | "remove">();
  const [readError, setReadError] = useState("");
  const [writeError, setWriteError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadHistory, setLoadHistory] = useState(0);
  const opener = useRef<HTMLButtonElement>(null);
  const approvalTrigger = useRef<HTMLButtonElement>(null);
  const historyTitle = useRef<HTMLHeadingElement>(null);
  const ledger = useRef<HTMLDivElement>(null);
  const savedScroll = useRef(0);
  const writeRequest = useRef<AbortController | null>(null);

  useEffect(() => () => writeRequest.current?.abort(), []);

  useLayoutEffect(() => {
    if (active && ledger.current) ledger.current.scrollTop = savedScroll.current;
  }, [active]);

  useEffect(() => {
    if (!vehicleId) return;
    const controller = new AbortController();
    setReadError("");
    api<VehicleHistory>(profile, vehiclePath(vehicleId), { signal: controller.signal })
      .then(detail => { if (!controller.signal.aborted) setHistory(detail); })
      .catch(failure => { if (!controller.signal.aborted) setReadError(failure.message); });
    return () => controller.abort();
  }, [loadHistory, profile, vehicleId]);

  function selectVehicle(id: string) {
    if (vehicleId === id) return;
    setVehicleId(id);
    setHistory(undefined);
    setReason("");
    setApproval(undefined);
    setReadError("");
    setWriteError("");
  }

  function closeDetail() {
    selectVehicle("");
    if (wide) opener.current?.focus({ preventScroll: true });
  }

  function resetPage() {
    setLimit(PAGE_SIZE);
    savedScroll.current = 0;
    if (ledger.current) ledger.current.scrollTop = 0;
  }

  function requestQuarantine(event: FormEvent) {
    event.preventDefault();
    if (reason.trim().length >= 3) setApproval("set");
  }

  async function confirmQuarantine() {
    if (!approval || writeRequest.current) return;
    const controller = new AbortController();
    writeRequest.current = controller;
    setBusy(true);
    setWriteError("");
    try {
      await api(profile, vehiclePath(vehicleId) + "/quarantine", {
        ...post({ reason: approval === "set" ? reason.trim() : null }), signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setApproval(undefined);
      setReason("");
      setLoadHistory(version => version + 1);
      await reload();
    } catch (failure) {
      if (!controller.signal.aborted) setWriteError((failure as Error).message);
    } finally {
      writeRequest.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const query = normalize(search);
  const eligible = summary.vehicles.filter(vehicle => category === "all" || vehicle.category === category);
  const matching = query ? summary.vehicles.filter(vehicle => vehicleMatchesQuery(vehicle, query)) : summary.vehicles;
  const vehicles = matching.filter(vehicle => category === "all" || vehicle.category === category);
  const counts = query ? matching.reduce((result, vehicle) => {
    result[vehicle.category]++;
    return result;
  }, { normal: 0, attention: 0, quarantine: 0 }) : summary.counts;
  const total = vehicles.length;
  const pageRows = vehicles.slice(0, limit);
  const checks = history?.sessions.slice().sort((a, b) => Date.parse(a.checked_at) - Date.parse(b.checked_at));
  const latestCheck = history?.vehicle.latest;
  const hasDetails = Boolean(vehicleId);

  function inspect(sessionId: string) {
    if (busy) return;
    savedScroll.current = ledger.current?.scrollTop ?? 0;
    selectVehicle("");
    openCheck(vehicleId, sessionId);
  }

  const details = <>
    <div className="register-detailbar">
      {wide ? <h2 ref={historyTitle} tabIndex={-1} id="history-title">История проверок</h2> : <>
        <SheetTitle>История проверок</SheetTitle>
        <SheetDescription className="sr-only">Данные машины {vehicleId}.</SheetDescription>
      </>}
      <Button variant="ghost" size="sm" disabled={busy} onClick={closeDetail}>Вернуться к списку</Button>
    </div>
    <div className="register-detailbody">
      <div className="register-plate"><VehiclePlate value={vehicleId} size="large"/></div>
      {!history && !readError && <div role="status" aria-label="Загружаем историю"><Skeleton className="h-24" /></div>}
      {readError && <Alert variant="destructive" role="alert"><AlertDescription>{readError}</AlertDescription>
        <Button variant="outline" onClick={() => { setReadError(""); setLoadHistory(version => version + 1); }}>Повторить</Button>
      </Alert>}
      {history && checks && <>
        <p className="muted">{history.vehicle.model || history.vehicle.make} · {history.vehicle.engine_model}</p>
        {latestCheck && <Button disabled={busy} onClick={() => inspect(latestCheck.session_id)}>Открыть последнюю проверку <ArrowUpRight/></Button>}
        {profile === "chief" && <section className="register-detailblock">
          <h3>Карантин</h3>
          <p className="muted">Отметка о карантине видна в списке машин.</p>
          {history.vehicle.category === "quarantine" ? <>
            <p>{history.vehicle.reason}</p>
            <Button ref={approvalTrigger} variant="outline" disabled={busy} onClick={() => setApproval("remove")}>Снять карантин</Button>
          </> : <form className="quarantine-form" onSubmit={requestQuarantine}>
            <Field>
              <FieldLabel htmlFor="quarantine-reason">Причина карантина</FieldLabel>
              <Input id="quarantine-reason" value={reason} onChange={event => setReason(event.target.value)}
                required minLength={3} maxLength={400} disabled={busy}/>
            </Field>
            <Button ref={approvalTrigger} type="submit" variant="outline" disabled={reason.trim().length < 3 || busy}>Поместить в карантин</Button>
          </form>}
        </section>}
        {checks.length > 0 ? <>
          <Trend checks={checks}/>
          <h3>Проверки по датам</h3>
          <ol className="register-events" aria-label="Проверки по датам">
            {checks.slice().reverse().map(check => {
              const issue = unusableDiagnosis(check);
              return <li key={check.session_id}>
                <div><Button variant="link" onClick={() => inspect(check.session_id)} disabled={busy}
                  aria-label={`Открыть проверку ${check.session_id} от ${checkDate(check.checked_at)}`}>
                  <time dateTime={check.checked_at}>{checkDate(check.checked_at)}</time><ArrowUpRight/>
                </Button></div>
                <p><strong>{issue || outcome[check.status].title}</strong></p>
                <p>{check.model_conflict || (issue ? "Повторите запись звука." : qualityLabel[check.signal_quality])}</p>
                {!issue && check.anomaly_score !== null && <p>Отклонение звука — {scorePoints(check.anomaly_score)} из 100 баллов.</p>}
              </li>;
            })}
          </ol>
        </> : <p>Проверок этой машины пока нет.</p>}
        <section className="register-detailblock">
          <h3>Заявки на дефектовку</h3>
          {history.tickets.length ? <ul>{history.tickets.map(ticket => <li key={ticket.id}>
            <span>{ticket.external_id && <strong>{ticket.external_id} · </strong>}{ticketStateLabel[ticket.state]}</span>
            <small>Запись {ticket.session_id} · срочность {urgencyLabel[ticket.urgency].toLowerCase()}</small>
          </li>)}</ul> : <p className="muted">Заявок пока нет.</p>}
        </section>
        <VehiclePhoto model={history.vehicle.model} engine={history.vehicle.engine_model}/>
      </>}
    </div>
  </>;

  return <section className="garage-register" aria-labelledby="fleet-title">
    <header className="workspace-heading register-heading">
      <h1 id="fleet-title">Парк</h1>
      <Badge variant="secondary">{summary.vehicles.length} ТС</Badge>
    </header>
    <p className="register-help muted">Выберите машину, чтобы открыть её проверки и заявки.</p>
    <div className="register-tools">
      <FleetSearch search={search} eligible={eligible} onChange={value => { setSearch(value); resetPage(); }}/>
      <div className="status-filters" role="group" aria-label="Состояние машины">
        {(["all", ...categories] as const).map(value =>
          <Button key={value} variant={value === category ? "secondary" : "outline"} aria-pressed={value === category}
            aria-label={value === "all" ? "Все" : categoryLabel[value]} aria-describedby={`fleet-count-${value}`}
            onClick={() => { setCategory(value); resetPage(); }}>
            {value === "all" ? "Все" : categoryLabel[value]}
            <span id={`fleet-count-${value}`} className="filter-count">{value === "all" ? matching.length : counts[value]}</span>
          </Button>)}
      </div>
    </div>
    <div className="register-layout" data-detail={wide && hasDetails}>
      <section className="register-ledger" aria-label="Очередь машин">
        <div className="register-columns" aria-hidden="true"><span>Машина</span><span>Двигатель</span><span>Состояние</span><span/></div>
        <div className="register-scroll" ref={ledger} onScroll={event => { if (active) savedScroll.current = event.currentTarget.scrollTop; }}>
          {!total && <div className="register-empty">
            <p role="status">{query ? "По этому запросу машины не найдены." : category === "quarantine" ? "Машин в карантине нет." : "В этом разделе машин пока нет."}</p>
            {(search || category !== "all") && <Button variant="outline" onClick={() => { setSearch(""); setCategory("all"); resetPage(); }}>Показать все машины</Button>}
          </div>}
          <ul className="register-rows">
            {pageRows.map(vehicle => <li key={vehicle.vehicle_id}>
              <Button variant="ghost" className="register-row" disabled={busy} aria-pressed={vehicleId === vehicle.vehicle_id}
                onClick={event => {
                  opener.current = event.currentTarget;
                  selectVehicle(vehicle.vehicle_id);
                  if (wide) requestAnimationFrame(() => historyTitle.current?.focus({ preventScroll: true }));
                }}>
                <span className="register-id"><VehiclePlate value={vehicle.vehicle_id}/><small>{vehicle.model || vehicle.make} · гараж {vehicle.garage_no}</small></span>
                <span className="register-engine">{vehicle.engine_model}</span>
                <span className="register-state"><Badge className="fleet-status" data-state={vehicle.category}>{categoryLabel[vehicle.category]}</Badge>
                   {vehicle.reason && <small>{vehicle.reason}{vehicle.priority && " · срочность " + urgencyLabel[vehicle.priority].toLowerCase()}</small>}</span>
                <ChevronRight className="register-arrow" aria-hidden="true"/>
              </Button>
            </li>)}
          </ul>
          {total > 0 && <div className="register-pagination">
            <span role="status">{pageRows.length} из {total} ТС</span>
            {pageRows.length < total && <Button variant="outline" onClick={() => {
              const nextIndex = pageRows.length;
              setLimit(current => current + PAGE_SIZE);
              requestAnimationFrame(() => ledger.current?.querySelectorAll<HTMLButtonElement>(".register-row")[nextIndex]?.focus());
            }}><ArrowDown/>Показать ещё машины</Button>}
          </div>}
        </div>
      </section>
      {wide && hasDetails && <section className="register-drawer" aria-labelledby="history-title">{details}</section>}
      {!wide && <Sheet open={active && hasDetails} onOpenChange={open => { if (!open && !busy) closeDetail(); }}>
        <SheetContent className="fleet-sheet" showCloseButton={false}
          finalFocus={() => active ? opener.current : false}>{details}</SheetContent>
      </Sheet>}
    </div>
    <AlertDialog open={active && Boolean(approval)} onOpenChange={open => {
      if (!open && !busy) { setApproval(undefined); setWriteError(""); }
    }}>
      <AlertDialogContent finalFocus={approvalTrigger}>
        <AlertDialogTitle>{approval === "set" ? "Поместить в карантин" : "Снять карантин"} · {vehicleId}</AlertDialogTitle>
        <AlertDialogDescription>{approval === "set" ? <>В списке машин появится отметка «Карантин». Причина — {reason.trim()}.</>
          : "Отметка «Карантин» исчезнет. В списке будет показано состояние по последней проверке."}</AlertDialogDescription>
        {writeError && <Alert variant="destructive" role="alert"><AlertDescription>{writeError}</AlertDescription></Alert>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Отмена</AlertDialogCancel>
          <Button disabled={busy} onClick={() => void confirmQuarantine()}>
            {approval === "set" ? "Подтвердить карантин" : "Подтвердить снятие"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </section>;
}
