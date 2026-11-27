from collections.abc import Iterable
import re
from uuid import uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb


def suggest_urgency(anomaly_type: str, anomaly_score: float | None) -> str:
    if anomaly_type in {"F02", "F03"}:
        return "high"
    base = "low" if anomaly_type == "F11" else "medium"
    if anomaly_score is not None and anomaly_score >= 0.85:
        return "medium" if base == "low" else "high"
    return base


class TicketError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _public(row: dict) -> dict:
    return {key: row[key] for key in (
        "version", "state", "vehicle_id", "session_id", "anomaly_type", "conclusion", "urgency",
        "operations", "spare_parts", "external_id", "outcome_reason", "created_at", "updated_at",
    )} | {"id": str(row["id"]), "references": row["references_data"]}


def get(connection: Connection, fleet_id: str, vehicle_id: str, session_id: str, *, locked=False) -> dict | None:
    query = "SELECT * FROM tickets WHERE fleet_id = %s AND vehicle_id = %s AND session_id = %s"
    row = connection.execute(
        query + (" FOR UPDATE" if locked else ""), (fleet_id, vehicle_id, session_id),
    ).fetchone()
    return _public(row) if row else None


def _editable_fields(conclusion, urgency, operations, spare_parts):
    if not isinstance(conclusion, str) or not conclusion.strip():
        raise TicketError(422, "Укажите заключение.")
    if urgency not in ("low", "medium", "high"):
        raise TicketError(422, "Выберите допустимую срочность.")
    normalized = []
    for values in (operations, spare_parts):
        items = [] if isinstance(values, str) else list(values)
        if isinstance(values, str) or not all(isinstance(value, str) and value.strip() for value in items):
            raise TicketError(422, "У каждой операции или запчасти должно быть название.")
        normalized.append(Jsonb([value.strip() for value in items]))
    return conclusion.strip(), urgency, *normalized


def _reference_rows(evidence: Iterable[dict]) -> list[dict]:
    references = {}
    for source in evidence:
        source_id = source.get("source_id")
        manual = source.get("manual")
        page = source.get("pdf_page")
        if (not isinstance(source_id, str) or not source_id.strip()
                or not isinstance(manual, str) or not manual.strip()
                or type(page) is not int or page < 1):
            raise TicketError(422, "Источник должен указывать применимое руководство и страницу PDF.")
        references.setdefault((manual.strip(), page), {
            "manual": manual.strip(), "pdf_page": page, "source_id": source_id,
        })
    return list(references.values())


def _lock(connection, fleet_id, vehicle_id, session_id, version=None):
    row = connection.execute(
        "SELECT * FROM tickets WHERE fleet_id = %s AND vehicle_id = %s AND session_id = %s FOR UPDATE",
        (fleet_id, vehicle_id, session_id),
    ).fetchone()
    if row is None:
        raise TicketError(404, "Черновик для этой проверки не найден.")
    if version is not None and row["version"] != version:
        raise TicketError(409, "Черновик изменился. Откройте текущую версию.")
    return row


def prepare(
    connection: Connection, fleet_id: str, vehicle_id: str, session_id: str, anomaly_type: str,
    evidence: Iterable[dict], *, conclusion: str | None = None, operations: Iterable[str] = (),
    urgency: str = "medium", replace_conclusion: str | None = None,
) -> dict:
    if not anomaly_type or re.fullmatch(r"F(0[1-9]|1[0-4])", anomaly_type) is None:
        raise TicketError(422, "Для черновика нужна аномалия выбранной проверки.")
    conclusion, urgency, proposed_operations, spare_parts = _editable_fields(
        conclusion or f"Требуется дефектовка по сигналу {anomaly_type}.", urgency, operations, (),
    )
    fields = (conclusion, urgency, proposed_operations, spare_parts)
    references = _reference_rows(evidence)
    with connection.transaction():
        row = connection.execute(
            """INSERT INTO tickets
                 (id, fleet_id, vehicle_id, session_id, anomaly_type, conclusion,
                  urgency, operations, spare_parts, references_data, verified_operations)
               SELECT %s, fleet_id, vehicle_id, session_id, %s, %s, %s, %s, %s, %s, %s
               FROM vehicle_sessions WHERE fleet_id = %s AND vehicle_id = %s AND session_id = %s
               ON CONFLICT (fleet_id, vehicle_id, session_id) DO NOTHING RETURNING *""",
            (uuid4(), anomaly_type, *fields, Jsonb(references), proposed_operations,
             fleet_id, vehicle_id, session_id),
        ).fetchone()
        if row is None:
            row = _lock(connection, fleet_id, vehicle_id, session_id)
            if row["state"] == "canceled":
                row = connection.execute(
                    """UPDATE tickets SET state = 'draft', version = version + 1, anomaly_type = %s,
                           conclusion = %s, urgency = %s, operations = %s, spare_parts = %s,
                           references_data = %s, verified_operations = %s, updated_at = now()
                       WHERE id = %s RETURNING *""",
                    (anomaly_type, *fields, Jsonb(references), proposed_operations, row["id"]),
                ).fetchone()
            elif (references and row["state"] == "draft" and row["anomaly_type"] == anomaly_type
                  and (row["verified_operations"] != proposed_operations.obj or row["references_data"] != references
                       or row["conclusion"] == replace_conclusion)):
                updated_operations = proposed_operations
                if row["operations"] and set(row["operations"]).issubset(proposed_operations.obj):
                    updated_operations = Jsonb(row["operations"])
                row = connection.execute(
                    """UPDATE tickets SET references_data = %s, verified_operations = %s,
                           version = version + 1, updated_at = now(), operations = %s,
                           conclusion = CASE WHEN conclusion = %s THEN %s ELSE conclusion END
                       WHERE id = %s RETURNING *""",
                    (Jsonb(references), proposed_operations, updated_operations, replace_conclusion, conclusion, row["id"]),
                ).fetchone()
    return _public(row)


def edit(connection: Connection, fleet_id: str, vehicle_id: str, session_id: str, version: int,
         *, conclusion: str, urgency: str, operations: list[str], spare_parts: list[str]) -> dict:
    fields = _editable_fields(conclusion, urgency, operations, spare_parts)
    with connection.transaction():
        row = _lock(connection, fleet_id, vehicle_id, session_id, version)
        if row["state"] != "draft":
            raise TicketError(409, "Редактировать можно только черновик.")
        row = connection.execute(
            """UPDATE tickets SET conclusion = %s, urgency = %s, operations = %s, spare_parts = %s,
                   version = version + 1, updated_at = now() WHERE id = %s RETURNING *""",
            (*fields, row["id"]),
        ).fetchone()
    return _public(row)


def confirm(connection: Connection, fleet_id: str, vehicle_id: str, session_id: str, version: int,
            *, anomaly_type: str, trace_id: str | None = None, evidence: dict | None = None) -> dict:
    with connection.transaction():
        row = _lock(connection, fleet_id, vehicle_id, session_id, version)
        if row["anomaly_type"] != anomaly_type:
            raise TicketError(409, "Аномалия изменилась. Сверьте черновик с выбранной проверкой.")
        if row["state"] == "canceled":
            raise TicketError(409, "Черновик отменён.")
        if row["state"] != "draft":
            return _public(row)
        if not row["operations"] or not row["references_data"]:
            raise TicketError(422, "Для отправки нужны операции и применимые страницы руководства.")
        if not set(row["operations"]).issubset(row["verified_operations"]):
            raise TicketError(422, "Верните подтверждённые руководством операции или заново подготовьте черновик.")
        if evidence is not None:
            current_operations = {item["operation"] for item in evidence.values()}
            if (not set(row["operations"]).issubset(current_operations)
                    or any(reference.get("source_id") not in evidence for reference in row["references_data"])):
                raise TicketError(422, "Заново подготовьте черновик с подтверждёнными страницами из текущего диалога.")
        if row["spare_parts"]:
            raise TicketError(422, "Очистите список запчастей. Для этой заявки нет подтверждённого перечня.")
        row = connection.execute(
            """UPDATE tickets SET state = 'queued', confirmed_at = now(), updated_at = now()
               WHERE id = %s RETURNING *""",
            (row["id"],),
        ).fetchone()
        trace = trace_id if trace_id and re.fullmatch(r"[0-9a-f]{32}", trace_id) else uuid4().hex
        connection.execute(
            "INSERT INTO ticket_outbox (id, ticket_id, ticket_version, trace_id) VALUES (%s, %s, %s, %s)",
            (uuid4(), row["id"], row["version"], trace),
        )
    return _public(row)


def cancel(connection: Connection, fleet_id: str, vehicle_id: str, session_id: str, version: int) -> dict:
    with connection.transaction():
        row = _lock(connection, fleet_id, vehicle_id, session_id, version)
        if row["state"] == "canceled":
            return _public(row)
        if row["state"] != "draft":
            raise TicketError(409, "Подтверждённая заявка уже передана на отправку.")
        row = connection.execute(
            "UPDATE tickets SET state = 'canceled', updated_at = now() WHERE id = %s RETURNING *",
            (row["id"],),
        ).fetchone()
    return _public(row)
