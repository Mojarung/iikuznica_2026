from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.agent import measurement as m


def reading(subject="electrode_gap", **updates):
    fields = dict(subject=subject, adjustment="cold", valve="intake", cylinder=8,
                  continuous_hot_edge_knock="yes", continues_measurement=False)
    return m.Observation(**(fields | updates))


@pytest.mark.parametrize(("input_value", "expected"), [
    ("-3 мкм", "-0.003"), ("1,2 сантиметра", "12"), ("860 µm", "0.860"),
    ("0.41 миллиметра", "0.41"), ("S-0022", None), ("0,23…0,42 мм", None),
])
def test_user_quantity(input_value, expected):
    assert m.measured_lengths(input_value) == ([Decimal(expected)] if expected else [])


@pytest.mark.parametrize(("value", "expected"), [
    ("0.62", "нижней границе"), ("0.77", "в допуске"), ("0.89", "верхней границе"),
    ("0.619", "ниже"), ("0.8901", "выше"),
])
def test_compare_reads_actual_interval(value, expected):
    assert expected in m.evaluate(reading(), Decimal(value), {"quote": "0,62…0,89 мм"})


@pytest.mark.parametrize(("updates", "value", "expected"), [
    ({"valve": "exhaust", "cylinder": 5}, ".165", "уменьшенный"),
    ({"valve": "exhaust", "cylinder": 8}, ".165", "ниже"),
    ({"cylinder": 1, "continuous_hot_edge_knock": "no"}, ".175", "ниже"),
    ({"adjustment": "warm"}, ".245", "температуре"),
    ({"valve": "unknown"}, ".175", "уточните номер"),
    ({}, ".255", "в допуске"),
])
def test_valve_conditions(updates, value, expected):
    assert expected in m.evaluate(reading("valve_clearance", **updates), Decimal(value),
                                  {"quote": "0,20…0,30 мм. Допускается 0,15…0,20 мм."})


def test_proof_rejects_changed_excerpt_and_revision():
    rule = m.RULES["electrode_gap"]
    base = dict(engine_scope=[m.ENGINE], manual_id=m.MANUAL, pdf_page=rule.page, source_sha256=m.REVISION,
                source_id="a", text=rule.start + " 0,12…0,13 мм. " + rule.end)
    for patch in ({}, {"source_sha256": "old"}, {"engine_scope": ["another"]}):
        knowledge = SimpleNamespace(page_passages=lambda *args: [base | patch])
        assert m.proof(knowledge, "training", m.ENGINE, rule) is None


def test_previous_value_only_for_same_continued_parameter(monkeypatch):
    import threading

    agent = SimpleNamespace(settings=SimpleNamespace(dialog_context_model="unit", reader_base_url="", llm_base_url=""),
                            text_http=None, model_slots=threading.Semaphore(1), knowledge=None)
    row = dict(engine=m.ENGINE, fleet_id="training", messages=[dict(role="assistant",
               measurement={"subject": "electrode_gap", "value_mm": "0.91"})])
    for selection in [reading(), reading("valve_clearance", continues_measurement=True), reading("other")]:
        monkeypatch.setattr(m, "request_structured", lambda *a, **k: (selection, 0))
        assert m.measurement_reply(agent, row, "Ещё вопрос") is None
    monkeypatch.setattr(m, "request_structured", lambda *a, **k: (reading(continues_measurement=True), 0))
    assert "Уточните" in m.measurement_reply(agent, row, "А 0,95?")["text"]
    monkeypatch.setattr(m, "request_structured", lambda *a, **k: (reading("changed_parameter"), 0))
    reply = m.measurement_reply(agent, row, "Это был другой размер")
    assert "отменяется" in reply["text"] and "measurement" not in reply
