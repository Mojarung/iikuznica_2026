from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import httpx
from psycopg import Connection


REVIEW_REASON = "ТОиР мог зарегистрировать заявку. Сверьте результат вручную перед повторной отправкой."
DEAD_DELIVERY_REASON = "Очередь исчерпала попытки доставки. Проверьте заявку вручную."


@dataclass(frozen=True)
class Receipt:
    state: Literal["registered", "rejected", "review"]
    external_id: str | None = None
    reason: str | None = None


def post_ticket(client: httpx.Client, base_url: str, payload: dict) -> Receipt:
    try:
        response = client.post(
            f"{base_url.rstrip('/')}/tickets", json=payload,
            timeout=httpx.Timeout(connect=2, read=4, write=2, pool=1), follow_redirects=False,
        )
    except (httpx.RequestError, httpx.InvalidURL):
        return Receipt("review", reason=REVIEW_REASON)
    if response.status_code in {400, 401, 403, 404, 418, 422}:
        return Receipt("rejected", reason=f"ТОиР отклонил заявку (HTTP {response.status_code}).")
    if response.status_code == 201:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("status") == "created":
            external_id = body.get("ticket_id")
            if isinstance(external_id, str) and external_id.strip():
                return Receipt("registered", external_id.strip())
    return Receipt("review", reason=REVIEW_REASON)


def claim_delivery(connection: Connection, event_id: UUID, ticket_id: UUID, version: int) -> dict | None:
    with connection.transaction():
        row = connection.execute(
            """UPDATE tickets AS t SET state = 'sending', sending_until = now() + interval '60 seconds',
                   updated_at = now()
               FROM ticket_outbox AS o
               WHERE t.id = %s AND t.version = %s AND t.state = 'queued'
                 AND o.id = %s AND o.ticket_id = t.id AND o.ticket_version = t.version
               RETURNING t.*""",
            (ticket_id, version, event_id),
        ).fetchone()
    if row is None:
        return None
    return {key: row[key] for key in (
        "vehicle_id", "session_id", "anomaly_type", "conclusion", "urgency", "operations", "spare_parts",
    )} | {"references": [
        {"manual": ref["manual"], "pdf_page": ref["pdf_page"]} for ref in row["references_data"]
    ]}


def deliver_event(connection: Connection, client: httpx.Client, url: str, event_id: UUID,
                  ticket_id: UUID, version: int) -> Receipt | None:
    payload = claim_delivery(connection, event_id, ticket_id, version)
    if payload is None:
        return None
    receipt = post_ticket(client, url, payload)
    with connection.transaction():
        connection.execute(
            """UPDATE tickets
               SET state = %s, external_id = %s, outcome_reason = %s, sending_until = NULL, updated_at = now()
               WHERE id = %s AND version = %s AND state = 'sending'""",
            (receipt.state, receipt.external_id, receipt.reason, ticket_id, version),
        )
    return receipt


def mark_dead_delivery(connection: Connection, event_id: UUID, ticket_id: UUID, version: int) -> bool:
    with connection.transaction():
        return connection.execute(
            """UPDATE tickets AS t SET state = 'review', outcome_reason = %s, updated_at = now()
               FROM ticket_outbox AS o
               WHERE t.id = %s AND t.version = %s AND t.state = 'queued'
                 AND o.id = %s AND o.ticket_id = t.id AND o.ticket_version = t.version""",
            (DEAD_DELIVERY_REASON, ticket_id, version, event_id),
        ).rowcount == 1


def review_expired(connection: Connection) -> int:
    with connection.transaction():
        return connection.execute(
            """UPDATE tickets SET state = 'review', outcome_reason = %s, sending_until = NULL, updated_at = now()
               WHERE state = 'sending' AND sending_until < now()""",
            (REVIEW_REASON,),
        ).rowcount
