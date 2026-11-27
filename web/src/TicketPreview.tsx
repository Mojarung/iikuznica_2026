import { type FormEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  api, ApiError, dialogPath, type Evidence, post, type Profile, type Ticket,
  ticketStateLabel, type Urgency, urgencyLabel, urgencyRecommendation,
} from "./api";

import { ArrowLeft } from "lucide-react";
import { VehiclePlate } from "./VehiclePlate";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogCancel, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";

function editFields(ticket: Ticket) {
  return {
    conclusion: ticket.conclusion,
    urgency: ticket.urgency,
    operations: ticket.operations.join("\n"),
    spareParts: ticket.spare_parts.join("\n"),
  };
}

function nonemptyLines(value: string) {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}

export function TicketPreview({
  profile, dialogId, dialogVersion, warning, confirmationDisabled, ticket, evidence, openSource, onChange, onRefresh, visible, close,
}: {
  profile: Profile;
  dialogId: string;
  dialogVersion: number;
  warning: boolean;
  confirmationDisabled: boolean;
  ticket: Ticket;
  evidence: Evidence[];
  openSource: (source: Evidence, opener: HTMLButtonElement) => void;
  onChange: (ticket: Ticket) => void;
  onRefresh: () => void;
  visible: boolean;
  close: () => void;
}) {
  const [fields, setFields] = useState(() => editFields(ticket));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [askConfirm, setAskConfirm] = useState(false);
  const [askCancel, setAskCancel] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [needsLatest, setNeedsLatest] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const confirmButton = useRef<HTMLButtonElement>(null);
  const writeRequest = useRef<AbortController | null>(null);
  useEffect(() => () => writeRequest.current?.abort(), []);
  useLayoutEffect(() => { if (visible) heading.current?.focus(); }, [visible]);
  const [acknowledgedVersion, setAcknowledgedVersion] = useState<number>();
  const lock = useRef(false);
  const latestChange = useRef(onChange);
  latestChange.current = onChange;
  const editable = ticket.state === "draft";
  const inFlight = ticket.state === "queued" || ticket.state === "sending";
  const base = dialogPath(dialogId) + "/ticket";
  const saved = editFields(ticket);
  const dirty = fields.conclusion !== saved.conclusion || fields.urgency !== saved.urgency
    || fields.operations !== saved.operations || fields.spareParts !== saved.spareParts;
  const validConclusion = Boolean(fields.conclusion.trim());
  const supportedOperations = ticket.references.length > 0 && nonemptyLines(fields.operations).length > 0;
  const warningAcknowledged = acknowledgedVersion === dialogVersion;
  const blocked = needsLatest ? "Загрузите актуальную версию заявки." :
    conflict || dirty ? "Сохраните изменения перед отправкой." :
    confirmationDisabled ? "Отправка недоступна для текущей проверки." :
    !validConclusion ? "Введите заключение механика." :
    !supportedOperations ? "Для отправки нужны работы и подтверждённые страницы руководства." :
    warning && !warningAcknowledged ? "Подтвердите, что учли помехи в записи." : "";
  const previousVersion = useRef(ticket.version);
  useEffect(() => {
    if (previousVersion.current === ticket.version) return;
    previousVersion.current = ticket.version;
    if (!dirty || !conflict) setFields(editFields(ticket));
    setAcknowledgedVersion(undefined);
  }, [ticket.version]);

  useEffect(() => {
    if (!inFlight) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const next = await api<Ticket>(profile, base, { signal: controller.signal });
        if (controller.signal.aborted) return;
        latestChange.current(next);
        if (next.state === "queued" || next.state === "sending") timer = window.setTimeout(refresh, 1250);
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError((failure as Error).message);
        timer = window.setTimeout(refresh, 3000);
      }
    }
    timer = window.setTimeout(refresh, 900);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [base, inFlight, profile]);

  async function loadLatest(signal: AbortSignal) {
    setNeedsLatest(true);
    try {
      const current = await api<Ticket>(profile, base, { signal });
      if (signal.aborted) return;
      setConflict(true);
      previousVersion.current = current.version;
      setAcknowledgedVersion(undefined);
      onChange(current);
      setNeedsLatest(false);
      setError("Версия заявки изменилась. Сверьте введённые поля с актуальной версией.");
    } catch {
      if (!signal.aborted) setError("Не удалось загрузить актуальную версию заявки.");
    }
  }

  async function retryLatest() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    const controller = new AbortController();
    writeRequest.current = controller;
    try {
      await loadLatest(controller.signal);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
      lock.current = false;
    }
  }

  async function write(action: "save" | "confirm" | "cancel") {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    const controller = new AbortController();
    writeRequest.current = controller;
    const { signal } = controller;
    try {
      const updated = action === "save"
        ? await api<Ticket>(profile, base, {
          method: "PATCH", signal,
          body: JSON.stringify({
            version: ticket.version, conclusion: fields.conclusion.trim(), urgency: fields.urgency,
            operations: nonemptyLines(fields.operations), spare_parts: nonemptyLines(fields.spareParts),
          }),
        })
        : await api<Ticket>(profile, base + "/" + action, { ...post({
          version: ticket.version,
          ...(action === "confirm" && warning ? { warning_acknowledged: warningAcknowledged, dialog_version: dialogVersion } : {}),
        }), signal });
      if (signal.aborted) return;
      previousVersion.current = updated.version;
      onChange(updated);
      setFields(editFields(updated));
      setAcknowledgedVersion(undefined);
      setConflict(false);
    } catch (failure) {
      if (signal.aborted) return;
      setError((failure as Error).message);
      if (failure instanceof ApiError && failure.status === 409) await loadLatest(signal);
    } finally {
      lock.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (editable && !needsLatest && (dirty || conflict) && validConclusion) void write("save");
  }

  return <section className="panel ticket-panel" aria-labelledby="ticket-heading">
    <Button variant="ghost" className="back-button" onClick={close}><ArrowLeft/>Вернуться к диагностике</Button>
    <div className="section-header">
      <h1 id="ticket-heading" ref={heading} tabIndex={-1}>Заявка на дефектовку</h1>
      <Badge variant="secondary" role="status">{ticketStateLabel[ticket.state]}
        {ticket.external_id && <> · <strong>{ticket.external_id}</strong></>}
      </Badge>
    </div>
    <p className="context-label ticket-context"><VehiclePlate value={ticket.vehicle_id}/><span>Запись {ticket.session_id}</span></p>
    {editable && <div className="ticket-intro">
      {ticket.references.length
        ? <p>Проверьте заключение и список работ. Сохраните правки, затем отправьте заявку в службу техобслуживания и ремонта (ТОиР).</p>
        : <p><strong>Черновик можно сохранить.</strong> Для отправки нужны работы и подтверждённые страницы руководства. Если таких страниц нет, передайте запись ответственному механику для очного осмотра.</p>}
    </div>}
    {ticket.state === "review" &&
      <p>Сверьте регистрацию с диспетчером ТОиР перед любыми дальнейшими действиями с заявкой.</p>}
    {ticket.state === "rejected" && <p>ТОиР отклонила заявку. Проверьте результат с диспетчером.</p>}
    {conflict && <details className="ticket-compare">
      <summary>Актуальная сохранённая версия</summary>
      <dl><dt>Заключение</dt><dd>{saved.conclusion}</dd><dt>Срочность</dt><dd>{urgencyLabel[saved.urgency]}</dd>
        <dt>Операции</dt><dd>{saved.operations || "—"}</dd><dt>Запчасти</dt><dd>{saved.spareParts || "—"}</dd></dl>
      {!editable && <><h3>Ваши несохранённые данные</h3>
        <dl><dt>Заключение</dt><dd>{fields.conclusion}</dd><dt>Срочность</dt><dd>{urgencyLabel[fields.urgency]}</dd>
          <dt>Операции</dt><dd>{fields.operations || "—"}</dd><dt>Запчасти</dt><dd>{fields.spareParts || "—"}</dd></dl></>}
    </details>}
    <form onSubmit={save}>
      <div className="ticket-fields">
        <Field>
          <FieldLabel htmlFor="ticket-conclusion">Заключение механика</FieldLabel>
          <Textarea id="ticket-conclusion" rows={3} value={editable ? fields.conclusion : ticket.conclusion} readOnly={!editable}
            required onChange={event => setFields({ ...fields, conclusion: event.target.value })}/>
        </Field>
        <Field>
          <FieldLabel htmlFor="ticket-urgency">Срочность дефектовки</FieldLabel>
          <select id="ticket-urgency" className="native-select" value={editable ? fields.urgency : ticket.urgency} disabled={!editable}
            aria-describedby="urgency-description" onChange={event => setFields({ ...fields, urgency: event.target.value as Urgency })}>
            {(Object.keys(urgencyLabel) as Urgency[]).map(urgency =>
              <option value={urgency} key={urgency}>{urgencyLabel[urgency]}</option>)}
          </select>
          <FieldDescription id="urgency-description">{urgencyRecommendation[editable ? fields.urgency : ticket.urgency]}</FieldDescription>
        </Field>
        <Field>
          <FieldLabel htmlFor="ticket-operations">Какие работы выполнить</FieldLabel>
          <Textarea id="ticket-operations" rows={3} value={editable ? fields.operations : saved.operations} readOnly={!editable}
            placeholder="Каждая работа с новой строки" onChange={event => setFields({ ...fields, operations: event.target.value })}/>
        </Field>
        <Field>
          <FieldLabel htmlFor="ticket-parts">Запчасти</FieldLabel>
          <Textarea id="ticket-parts" rows={2} value={editable ? fields.spareParts : saved.spareParts} readOnly={!editable}
            placeholder="Запчасти не указаны" onChange={event => setFields({ ...fields, spareParts: event.target.value })}/>
        </Field>
      </div>
      <h3>Страницы руководства</h3>
      {!ticket.references.length && <p className="muted">
        Подтверждённых страниц с работами для этого узла пока нет.
      </p>}
      <ul className="references">
        {ticket.references.map((reference) => {
          const source = evidence.find((entry) => reference.source_id ? entry.source_id === reference.source_id
            : entry.manual === reference.manual && entry.pdf_page === reference.pdf_page);
          const label = reference.manual + " · PDF " + reference.pdf_page;
          return <li key={label}>{source
            ? <Button type="button" variant="link" className="source-link"
                onClick={(event) => openSource(source, event.currentTarget)}>{label}</Button>
            : label}</li>;
        })}
      </ul>
      {error && <Alert variant="destructive" role="alert"><AlertDescription>{error}</AlertDescription></Alert>}
      {needsLatest && <Button type="button" variant="outline" disabled={busy} onClick={() => void retryLatest()}>Загрузить актуальную версию</Button>}
      {editable && <>
        {warning && <label className="ticket-warning">
          <input type="checkbox" checked={warningAcknowledged} disabled={busy || confirmationDisabled}
            onChange={event => setAcknowledgedVersion(event.target.checked ? dialogVersion : undefined)}/>
          Запись с помехами. Подтверждаю, что учёл предупреждение.
        </label>}
        {blocked && <p className="muted" id="ticket-action-help" role="status">{blocked}</p>}
        <div className="ticket-actions">
          <Button type="submit" variant="outline" disabled={busy || needsLatest || (!dirty && !conflict) || !validConclusion}>Сохранить изменения</Button>
          <Button ref={confirmButton} type="button" disabled={busy || Boolean(blocked)}
            aria-describedby={blocked ? "ticket-action-help" : undefined} onClick={() => setAskConfirm(true)}>Подтвердить отправку</Button>
          <Button type="button" variant="ghost" disabled={busy || confirmationDisabled || dirty || conflict || needsLatest}
            onClick={onRefresh}>Обновить страницы руководства</Button>
          <Button type="button" variant="destructive" disabled={busy || needsLatest || conflict}
            onClick={() => setAskCancel(true)}>Отменить заявку</Button>
        </div>
      </>}
    </form>
    <AlertDialog open={askConfirm && visible} onOpenChange={setAskConfirm}>
      <AlertDialogContent finalFocus={confirmButton}>
        <AlertDialogTitle>Отправить заявку в ТОиР?</AlertDialogTitle>
        <AlertDialogDescription>Машина {ticket.vehicle_id}, запись {ticket.session_id}. Срочность — {urgencyLabel[ticket.urgency].toLowerCase()}.</AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Вернуться</AlertDialogCancel>
          <Button disabled={busy || Boolean(blocked)} onClick={() => { setAskConfirm(false); void write("confirm"); }}>Отправить в ТОиР</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
    <AlertDialog open={askCancel && visible} onOpenChange={setAskCancel}>
      <AlertDialogContent>
        <AlertDialogTitle>Отменить эту заявку?</AlertDialogTitle>
        <AlertDialogDescription>Черновик получит статус «Отменена» в истории машины.</AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel>Оставить черновик</AlertDialogCancel>
          <Button variant="destructive" disabled={busy} onClick={() => { setAskCancel(false); void write("cancel"); }}>Да, отменить заявку</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </section>;
}
