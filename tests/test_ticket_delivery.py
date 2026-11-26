from concurrent.futures import ThreadPoolExecutor
from itertools import count
import json
import os
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pika
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest
from fastapi.testclient import TestClient

from mock_toir import app as mock_toir


PAIR = ("pilot", "B418HK98", "S-0009")
EVIDENCE = [{"source_id": "c1-source", "manual": "236-3902150-Б РЭ", "pdf_page": 31}]


@pytest.fixture
def toir(monkeypatch):
    monkeypatch.setattr(mock_toir, "_counter", count(1))
    monkeypatch.setattr(mock_toir, "TICKETS", [])
    with TestClient(mock_toir.app) as client:
        yield client


@pytest.fixture
def connect():
    from app.config import Settings
    url = os.getenv("TEST_DATABASE_URL") or Settings().database_url
    schema = f"ticket_test_{uuid4().hex}"
    try:
        admin = psycopg.connect(url, autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        if os.getenv("TEST_DATABASE_URL"):
            raise
        pytest.skip("Для проверок доставки требуется PostgreSQL")

    with admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

        def open_db():
            return psycopg.connect(
                url, autocommit=True, row_factory=dict_row, connect_timeout=2,
                options=f"-c search_path={schema}",
            )

        try:
            with open_db() as connection:
                for name in ("001_fleet.sql", "003_tickets.sql", "005_ticket_evidence.sql"):
                    connection.execute((Path("migrations") / name).read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO vehicles (fleet_id, vehicle_id, profile) VALUES (%s, %s, '{}')",
                    PAIR[:2],
                )
                connection.execute(
                    "INSERT INTO vehicle_sessions VALUES (%s, %s, %s, now(), '{}')", PAIR,
                )
            yield open_db
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def draft(connection, *, evidence=EVIDENCE, operations=("Проверить тепловые зазоры по руководству",)):
    from app.tickets.service import prepare
    return prepare(connection, *PAIR, "F01", evidence, operations=operations)


def event(connection):
    return connection.execute("SELECT id, ticket_id, ticket_version, trace_id FROM ticket_outbox").fetchone()


def test_accepted_v6_urgencies_use_real_mock(toir):
    from app.tickets.dispatch import post_ticket
    payload = {
        "vehicle_id": "B418HK98", "session_id": "S-0009", "anomaly_type": "F01",
        "conclusion": "Возможное отклонение клапанного механизма",
        "operations": ["Проверить тепловые зазоры"],
        "spare_parts": [],
        "references": [{"manual": "236-3902150-Б РЭ", "pdf_page": 31}],
    }
    for number, urgency in enumerate(("low", "medium", "high"), 1):
        result = post_ticket(toir, "http://testserver", {**payload, "urgency": urgency})
        assert (result.state, result.external_id) == ("registered", f"TKT-{number:04d}")
    assert toir.get("/health").json()["tickets"] == 3


def test_prior_contract_rejected_by_actual_mock(toir):
    from app.tickets.dispatch import post_ticket
    result = post_ticket(toir, "http://testserver", {"vehicle_id": "B418HK98", "fault_id": "F01"})
    assert result.state == "rejected"
    assert result.external_id is None
    assert toir.get("/health").json()["tickets"] == 0


@pytest.mark.parametrize(("code", "body"), [(201, {"ticket_id": " "}), (503, {}), (200, {"ticket_id": "X"})])
def test_ambiguous_confirmation_requires_review(code, body):
    from app.tickets.dispatch import post_ticket
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(code, json=body))) as client:
        result = post_ticket(client, "http://toir", {})
    assert result.state == "review"
    assert result.external_id is None


def test_cancel_or_edit_requires_current_version_and_does_not_publish(connect):
    from app.tickets.service import TicketError, cancel, confirm, edit
    with connect() as connection:
        first = draft(connection)
        revised = edit(connection, *PAIR, first["version"], conclusion="Уточнили описание", urgency="high",
                       operations=["Проверить зазор"], spare_parts=[])
        with pytest.raises(TicketError) as stale:
            confirm(connection, *PAIR, first["version"], anomaly_type="F01")
        assert stale.value.status == 409
        assert cancel(connection, *PAIR, revised["version"])["state"] == "canceled"
        with pytest.raises(TicketError) as canceled:
            confirm(connection, *PAIR, revised["version"], anomaly_type="F01")
        assert canceled.value.status == 409
        assert event(connection) is None


def test_unverified_work_stays_draft(connect):
    from app.tickets.service import TicketError, confirm
    with connect() as connection:
        current = draft(connection, evidence=[], operations=[])
        with pytest.raises(TicketError) as unsupported:
            confirm(connection, *PAIR, current["version"], anomaly_type="F01")
        assert unsupported.value.status == 422
        assert event(connection) is None


@pytest.mark.parametrize(("operations", "parts"), [
    (["Заменить турбокомпрессор"], []),
    (["Проверить тепловые зазоры по руководству"], ["Турбокомпрессор"]),
])
def test_edits_without_support_cannot_create_an_outbox_event(connect, operations, parts):
    from app.tickets.service import TicketError, confirm, edit

    with connect() as connection:
        initial = draft(connection)
        edited = edit(connection, *PAIR, initial["version"], conclusion="Требуется дефектовка.",
                      urgency="high", operations=operations, spare_parts=parts)
        with pytest.raises(TicketError) as error:
            confirm(connection, *PAIR, edited["version"], anomaly_type="F01")
        assert error.value.status == 422
        assert connection.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 0


def test_new_evidence_fills_an_empty_draft_and_requires_fresh_confirmation(connect):
    from app.tickets.service import TicketError, confirm
    with connect() as connection:
        empty = draft(connection, evidence=[], operations=[])
        ready = draft(connection, operations=(operation for operation in ("Осмотреть клапанный механизм",)))
        assert (ready["id"], ready["version"]) == (empty["id"], empty["version"] + 1)
        assert ready["operations"] == ["Осмотреть клапанный механизм"]
        with pytest.raises(TicketError) as stale:
            confirm(connection, *PAIR, empty["version"], anomaly_type="F01")
        assert stale.value.status == 409
        assert confirm(connection, *PAIR, ready["version"], anomaly_type="F01")["state"] == "queued"


def test_mismatched_live_anomaly_cannot_send(connect):
    from app.tickets.service import TicketError, confirm
    with connect() as connection:
        current = draft(connection)
        with pytest.raises(TicketError) as mismatched:
            confirm(connection, *PAIR, current["version"], anomaly_type="F03")
        assert mismatched.value.status == 409
        assert event(connection) is None


def test_concurrent_confirmations_and_redelivery_result_in_one_registration(connect, toir):
    from app.tickets.dispatch import deliver_event
    from app.tickets.service import confirm, get

    with connect() as connection:
        version = draft(connection)["version"]
    gate = Barrier(2)

    def two_clicks():
        with connect() as connection:
            gate.wait(timeout=5)
            return confirm(connection, *PAIR, version, anomaly_type="F01")

    with ThreadPoolExecutor(max_workers=2) as threads:
        first = threads.submit(two_clicks)
        second = threads.submit(two_clicks)
        assert first.result(timeout=5)["id"] == second.result(timeout=5)["id"]

    with connect() as connection:
        outgoing = event(connection)
        assert connection.execute("SELECT count(*) FROM ticket_outbox").fetchone()["count"] == 1
        for _ in range(2):
            deliver_event(connection, toir, "http://testserver", outgoing["id"],
                          outgoing["ticket_id"], outgoing["ticket_version"])

    with connect() as connection:
        restored = get(connection, *PAIR)
        assert restored["state"] == "registered"
        assert restored["external_id"] == "TKT-0001"
    assert toir.get("/health").json()["tickets"] == 1


def test_lost_reply_preserves_uncertainty_without_retry(connect, toir):
    from app.tickets.dispatch import deliver_event
    from app.tickets.service import confirm, get

    def lose_response(request):
        registered = toir.post("/tickets", json=json.loads(request.content))
        assert registered.status_code == 201
        raise httpx.ReadTimeout("receipt lost", request=request)

    with connect() as connection:
        confirm(connection, *PAIR, draft(connection)["version"], anomaly_type="F01")
        outgoing = event(connection)
        with httpx.Client(transport=httpx.MockTransport(lose_response)) as client:
            for _ in range(2):
                deliver_event(connection, client, "http://toir", outgoing["id"],
                              outgoing["ticket_id"], outgoing["ticket_version"])
        record = get(connection, *PAIR)
        assert record["state"] == "review"
        assert record["external_id"] is None
    assert toir.get("/health").json()["tickets"] == 1


def test_expired_sending_after_crash_is_never_posted_again(connect, toir):
    from app.tickets.dispatch import claim_delivery, deliver_event, review_expired
    from app.tickets.service import confirm, get

    with connect() as connection:
        confirm(connection, *PAIR, draft(connection)["version"], anomaly_type="F01")
        outgoing = event(connection)
        keys = (outgoing["id"], outgoing["ticket_id"], outgoing["ticket_version"])
        payload = claim_delivery(connection, *keys)
        assert toir.post("/tickets", json=payload).status_code == 201
        connection.execute("UPDATE tickets SET sending_until = now() - interval '1 second'")
    with connect() as restarted:
        deliver_event(restarted, toir, "http://testserver", *keys)
        assert review_expired(restarted) == 1
        record = get(restarted, *PAIR)
        assert record["state"] == "review"
        assert record["external_id"] is None
    assert toir.get("/health").json()["tickets"] == 1


@pytest.fixture
def broker():
    from app.config import Settings
    url = os.getenv("TEST_RABBITMQ_URL") or Settings().rabbitmq_url
    try:
        connection = pika.BlockingConnection(pika.URLParameters(url))
    except pika.exceptions.AMQPConnectionError:
        if os.getenv("TEST_RABBITMQ_URL"):
            raise
        pytest.skip("Для проверки доставки требуется RabbitMQ")

    with connection:
        channel = connection.channel()
        queue = f"ticket-test-{uuid4().hex}"
        try:
            yield channel, queue
        finally:
            if channel.is_open:
                channel.queue_delete(queue)
                channel.queue_delete(f"{queue}.dead")


def test_lost_publisher_confirm_keeps_event_recoverable(connect, toir, broker):
    from app.tickets.service import confirm, get
    from app.workers.outbox import consume_one, declare_queue, publish_pending

    channel, queue = broker
    declare_queue(channel, queue)
    channel.confirm_delivery()

    class LoseAcknowledgement:
        def basic_publish(self, **kwargs):
            channel.basic_publish(**kwargs)
            raise pika.exceptions.AMQPConnectionError("publisher confirm lost")

    with connect() as connection:
        confirm(connection, *PAIR, draft(connection)["version"], anomaly_type="F01")
        initial_id = event(connection)["id"]
        with pytest.raises(pika.exceptions.AMQPConnectionError):
            publish_pending(connection, LoseAcknowledgement(), queue)
        assert connection.execute("SELECT published_at FROM ticket_outbox").fetchone()["published_at"] is None
        assert publish_pending(connection, channel, queue) == 1
        assert event(connection)["id"] == initial_id
        for _ in range(2):
            assert consume_one(connection, channel, toir, "http://testserver", queue)
        assert get(connection, *PAIR)["external_id"] == "TKT-0001"
    assert toir.get("/health").json()["tickets"] == 1


def test_malformed_queue_message_is_dead_lettered(connect, toir, broker):
    from app.workers.outbox import consume_one, declare_queue

    channel, queue = broker
    declare_queue(channel, queue)
    channel.confirm_delivery()
    channel.basic_publish(exchange="", routing_key=queue, body=b'{"version": "oops"}', mandatory=True)
    with connect() as connection:
        assert consume_one(connection, channel, toir, "http://testserver", queue)
        assert not consume_one(connection, channel, toir, "http://testserver", queue)
    assert channel.queue_declare(f"{queue}.dead", passive=True).method.message_count == 1
    assert toir.get("/health").json()["tickets"] == 0


def test_exhausted_delivery_moves_queued_ticket_to_review_without_post(connect, toir, broker):
    from app.tickets.service import confirm, get
    from app.workers.outbox import consume_dead_one, declare_queue, publish_pending

    channel, queue = broker
    declare_queue(channel, queue)
    channel.confirm_delivery()
    with connect() as connection:
        confirm(connection, *PAIR, draft(connection)["version"], anomaly_type="F01")
        assert publish_pending(connection, channel, queue) == 1
        deadline = monotonic() + 5
        while not channel.queue_declare(f"{queue}.dead", passive=True).method.message_count:
            assert monotonic() < deadline, "RabbitMQ did not dead-letter the exhausted delivery"
            delivery, _, _ = channel.basic_get(queue, auto_ack=False)
            if delivery:
                channel.basic_reject(delivery.delivery_tag, requeue=True)
            else:
                sleep(0.01)
        assert get(connection, *PAIR)["state"] == "queued"
        assert consume_dead_one(connection, channel, queue)
        assert not consume_dead_one(connection, channel, queue)
        ticket = get(connection, *PAIR)
        assert ticket["state"] == "review"
        assert ticket["external_id"] is None
        assert ticket["outcome_reason"]
    assert toir.get("/health").json()["tickets"] == 0


def test_dead_letter_does_not_override_in_flight_receipt_or_registered_ticket(connect, toir):
    from app.tickets.dispatch import claim_delivery, deliver_event, mark_dead_delivery
    from app.tickets.service import confirm, get

    with connect() as connection:
        confirm(connection, *PAIR, draft(connection)["version"], anomaly_type="F01")
        outgoing = event(connection)
        keys = (outgoing["id"], outgoing["ticket_id"], outgoing["ticket_version"])
        assert not mark_dead_delivery(connection, keys[0], uuid4(), keys[2])
        assert get(connection, *PAIR)["state"] == "queued"

        def accept_while_duplicate_is_dead(request):
            with connect() as concurrent:
                assert not mark_dead_delivery(concurrent, *keys)
                assert get(concurrent, *PAIR)["state"] == "sending"
            response = toir.post("/tickets", json=json.loads(request.content))
            return httpx.Response(response.status_code, json=response.json())

        with httpx.Client(transport=httpx.MockTransport(accept_while_duplicate_is_dead)) as client:
            assert deliver_event(connection, client, "http://toir", *keys).external_id == "TKT-0001"
        assert not mark_dead_delivery(connection, *keys)
        assert claim_delivery(connection, *keys) is None
        assert get(connection, *PAIR)["state"] == "registered"
    assert toir.get("/health").json()["tickets"] == 1
