import argparse
import json
import logging
import re
from time import monotonic, sleep
from uuid import UUID, uuid4

import httpx
import pika
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.config import Settings
from app.tickets.dispatch import deliver_event, mark_dead_delivery, review_expired


LOG = logging.getLogger(__name__)
QUEUE = "digital-mechanic.tickets.v1"


def declare_queue(channel, queue: str = QUEUE) -> None:
    channel.queue_declare(f"{queue}.dead", durable=True)
    channel.queue_declare(
        queue, durable=True, arguments={
            "x-queue-type": "quorum",
            "x-delivery-limit": 4,
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": f"{queue}.dead",
        },
    )


def publish_pending(connection, channel, queue: str = QUEUE) -> int:
    lease = uuid4()
    with connection.transaction():
        events = connection.execute(
            """WITH ready AS (
                   SELECT id FROM ticket_outbox
                   WHERE published_at IS NULL AND (lease_until IS NULL OR lease_until < now())
                   ORDER BY created_at, id LIMIT 10 FOR UPDATE SKIP LOCKED
               )
               UPDATE ticket_outbox AS o SET lease_token = %s, lease_until = now() + interval '45 seconds'
               FROM ready WHERE o.id = ready.id
               RETURNING o.id, o.ticket_id, o.ticket_version, o.trace_id""",
            (lease,),
        ).fetchall()

    try:
        for event in events:
            event_id = str(event["id"])
            trace_id = event["trace_id"]
            body = json.dumps({
                "event_id": event_id, "ticket_id": str(event["ticket_id"]),
                "version": event["ticket_version"], "trace_id": trace_id,
            }).encode()
            channel.basic_publish(
                exchange="", routing_key=queue, body=body, mandatory=True,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=pika.DeliveryMode.Persistent,
                    message_id=event_id, correlation_id=trace_id,
                ),
            )
            with connection.transaction():
                connection.execute(
                    """UPDATE ticket_outbox SET published_at = now(), lease_until = NULL, lease_token = NULL
                       WHERE id = %s AND lease_token = %s""",
                    (event["id"], lease),
                )
            LOG.info("outbox_published trace_id=%s event_id=%s", trace_id, event_id)
    except pika.exceptions.AMQPError:
        with connection.transaction():
            connection.execute(
                "UPDATE ticket_outbox SET lease_until = NULL, lease_token = NULL WHERE lease_token = %s",
                (lease,),
            )
        raise
    return len(events)


def _decode_event(body: bytes):
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("event is not an object")
    if any(not isinstance(data.get(key), str) for key in ("event_id", "ticket_id", "trace_id")):
        raise ValueError("invalid event IDs")
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise ValueError("invalid ticket version")
    trace_id = data["trace_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id):
        raise ValueError("invalid trace ID")
    return UUID(data["event_id"]), UUID(data["ticket_id"]), version, trace_id


def consume_one(connection, channel, client, url: str, queue: str = QUEUE) -> bool:
    method, _, body = channel.basic_get(queue, auto_ack=False)
    if method is None:
        return False
    try:
        event_id, ticket_id, version, trace_id = _decode_event(body)
    except (ValueError, UnicodeError):
        channel.basic_reject(method.delivery_tag, requeue=False)
        LOG.warning("outbox_invalid_event")
        return True

    started = monotonic()
    receipt = deliver_event(connection, client, url, event_id, ticket_id, version)
    channel.basic_ack(method.delivery_tag)
    if receipt:
        LOG.info("toir_result trace_id=%s event_id=%s state=%s elapsed_ms=%.0f",
                 trace_id, event_id, receipt.state, (monotonic() - started) * 1000)
    return True


def consume_dead_one(connection, channel, queue: str = QUEUE) -> bool:
    method, _, body = channel.basic_get(f"{queue}.dead", auto_ack=False)
    if method is None:
        return False
    try:
        event_id, ticket_id, version, trace_id = _decode_event(body)
    except ValueError:
        LOG.warning("outbox_unmatched_dead_letter")
    else:
        if mark_dead_delivery(connection, event_id, ticket_id, version):
            LOG.warning("outbox_exhausted trace_id=%s event_id=%s", trace_id, event_id)
    channel.basic_ack(method.delivery_tag)
    return True


def _run(role: str, settings: Settings, pool: ConnectionPool, client: httpx.Client) -> None:
    params = pika.URLParameters(settings.rabbitmq_url)
    params.socket_timeout = 3
    params.stack_timeout = 5
    params.blocked_connection_timeout = 5
    params.heartbeat = 15
    with pika.BlockingConnection(params) as broker:
        channel = broker.channel()
        declare_queue(channel)
        if role == "relay":
            channel.confirm_delivery()
        next_review = 0.0
        while True:
            with pool.connection() as db:
                if role == "relay":
                    has_work = publish_pending(db, channel)
                else:
                    if monotonic() >= next_review:
                        count = review_expired(db)
                        if count:
                            LOG.warning("toir_expired_deliveries count=%d", count)
                        next_review = monotonic() + 5
                    has_work = consume_one(db, channel, client, settings.toir_url)
                    if consume_dead_one(db, channel):
                        has_work = True
            if not has_work:
                broker.sleep(0.25)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("relay", "deliver"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pika").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    with ConnectionPool(
        settings.database_url,
        kwargs={"autocommit": True, "row_factory": dict_row, "connect_timeout": 3},
        min_size=1, max_size=2, timeout=3, open=False,
    ) as pool, httpx.Client() as client:
        while True:
            try:
                if args.role == "deliver":
                    with pool.connection() as db:
                        review_expired(db)
                _run(args.role, settings, pool, client)
            except (pika.exceptions.AMQPError, psycopg.OperationalError, PoolTimeout) as error:
                LOG.warning("outbox_dependency_unavailable role=%s type=%s", args.role, type(error).__name__)
                sleep(2)


if __name__ == "__main__":
    main()
