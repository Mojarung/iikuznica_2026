import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  api, ApiError, dialogPath, type Evidence, post, type Profile, type Ticket,
  ticketStateLabel, type Urgency, urgencyLabel, urgencyRecommendation,
} from "./api";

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
  profile, dialogId, dialogVersion, warning, confirmationDisabled, ticket, evidence, openSource, onChange, onRefresh,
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
}) {
  const [fields, setFields] = useState(() => editFields(ticket));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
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

  async function write(action: "save" | "confirm" | "cancel") {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      const updated = action === "save"
        ? await api<Ticket>(profile, base, {
          method: "PATCH",
          body: JSON.stringify({
            version: ticket.version, conclusion: fields.conclusion.trim(), urgency: fields.urgency,
            operations: nonemptyLines(fields.operations), spare_parts: nonemptyLines(fields.spareParts),
          }),
        })
        : await api<Ticket>(profile, base + "/" + action, post({
          version: ticket.version,
          ...(action === "confirm" && warning ? { warning_acknowledged: warningAcknowledged, dialog_version: dialogVersion } : {}),
        }));
      onChange(updated);
      setFields(editFields(updated));
    } catch (failure) {
      setError((failure as Error).message);
      if (failure instanceof ApiError && failure.status === 409) {
        const current = await api<Ticket>(profile, base).catch(() => undefined);
        if (current) {
          onChange(current);
          setFields(editFields(current));
        }
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (dirty && validConclusion) void write("save");
  }

  return <section className="panel ticket-panel" aria-labelledby="ticket-heading">
    <div className="section-header">
      <h2 id="ticket-heading">Заявка на дефектовку</h2>
      <div className={`status-badge ticket-${ticket.state}`} role="status">{ticketStateLabel[ticket.state]}
        {ticket.external_id && <> · <strong>{ticket.external_id}</strong></>}
      </div>
    </div>
    <p className="context-label">{ticket.vehicle_id} · {ticket.session_id} · {ticket.anomaly_type}</p>
    {ticket.state === "review" &&
      <p>Сверьте регистрацию с диспетчером ТОиР перед любыми дальнейшими действиями с заявкой.</p>}
    {ticket.state === "rejected" && <p>ТОиР отклонила заявку. Проверьте результат с диспетчером.</p>}
    <form onSubmit={save}>
      <div className="ticket-fields">
        <label>Заключение механика
          <textarea rows={3} value={editable ? fields.conclusion : ticket.conclusion} readOnly={!editable}
            required onChange={(event) => setFields({ ...fields, conclusion: event.target.value })}/>
        </label>
        <label>Срочность дефектовки
          <select value={editable ? fields.urgency : ticket.urgency} disabled={!editable}
            onChange={(event) => setFields({ ...fields, urgency: event.target.value as Urgency })}>
            {(Object.keys(urgencyLabel) as Urgency[]).map((urgency) =>
              <option value={urgency} key={urgency}>{urgencyLabel[urgency]}</option>)}
          </select>
          <small>{urgencyRecommendation[editable ? fields.urgency : ticket.urgency]}</small>
        </label>
        <label>Операции
          <textarea rows={3} value={editable ? fields.operations : saved.operations} readOnly={!editable}
            placeholder="По одной операции на строку"
            onChange={(event) => setFields({ ...fields, operations: event.target.value })}/>
        </label>
        <label>Запчасти
          <textarea rows={2} value={editable ? fields.spareParts : saved.spareParts} readOnly={!editable}
            placeholder="Запчасти не указаны"
            onChange={(event) => setFields({ ...fields, spareParts: event.target.value })}/>
        </label>
      </div>
      <h3>Основания</h3>
      {!ticket.references.length && <p className="muted">
        Для этого двигателя и предполагаемого узла не найдена подтверждённая страница с операциями.
        Для дефектовки вне сервиса передайте ответственному механику запись и описание признака.
        Перечень работ определит механик после очной проверки.
      </p>}
      <ul className="references">
        {ticket.references.map((reference) => {
          const source = evidence.find((entry) => reference.source_id ? entry.source_id === reference.source_id
            : entry.manual === reference.manual && entry.pdf_page === reference.pdf_page);
          const label = reference.manual + " · PDF " + reference.pdf_page;
          return <li key={label}>{source
            ? <button type="button" className="text-button"
                onClick={(event) => openSource(source, event.currentTarget)}>{label}</button>
            : label}</li>;
        })}
      </ul>
      {error && <p className="error" role="alert">{error}</p>}
      {editable && <>
        {dirty && <p className="muted" role="status">Сохраните изменения, чтобы подтвердить отправку этой версии.</p>}
        {warning && <label>
          <input type="checkbox" checked={warningAcknowledged} disabled={busy || confirmationDisabled}
            onChange={(event) => setAcknowledgedVersion(event.target.checked ? dialogVersion : undefined)}/>
          Запись с помехами. Подтверждаю, что учёл предупреждение.
        </label>}
        <div className="ticket-actions">
          <button type="submit" className="secondary" disabled={busy || !dirty || !validConclusion}>Сохранить изменения</button>
          <button type="button" className="primary"
            disabled={busy || confirmationDisabled || dirty || !validConclusion || !supportedOperations
              || (warning && !warningAcknowledged)}
            onClick={() => void write("confirm")}>Подтвердить отправку</button>
          <button type="button" className="text-button" disabled={busy || confirmationDisabled}
            onClick={onRefresh}>Обновить основания</button>
          <button type="button" className="text-button" disabled={busy}
            onClick={() => void write("cancel")}>Отменить заявку</button>
        </div>
      </>}
    </form>
  </section>;
}
