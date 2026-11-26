from pathlib import Path

import pytest


@pytest.fixture
def fleet(pg):
    from app.fleet.seed import read_fleet, seed_fleet

    with pg.connection() as connection:
        seed_fleet(connection, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    return pg


def test_quarantine_counts_order_and_history(fleet):
    from app.fleet.history import overview, quarantine, vehicle_history

    with fleet.connection() as connection:
        assert overview(connection, "demo")["counts"] == {"normal": 25, "attention": 25, "quarantine": 0}
        quarantine(connection, "demo", "B418HK98", "Проверка клапанного механизма", "chief")
        updated = overview(connection, "demo")
        assert updated["counts"] == {"normal": 25, "attention": 24, "quarantine": 1}
        assert updated["vehicles"][0]["vehicle_id"] == "B418HK98"
        history = vehicle_history(connection, "demo", "B418HK98")
        assert [item["session_id"] for item in history["sessions"]][:2] == ["S-0009", "S-0008"]
        quarantine(connection, "demo", "B418HK98", None, "chief")
        assert overview(connection, "demo")["counts"] == {"normal": 25, "attention": 25, "quarantine": 0}


def test_failed_recording_remains_a_gap(fleet):
    from app.fleet.history import vehicle_history

    with fleet.connection() as connection:
        history = vehicle_history(connection, "demo", "P456AT178")
        assert history["vehicle"]["category"] == "attention"
        assert history["sessions"][0]["session_id"] == "S-0003"
        assert history["sessions"][0]["anomaly_score"] is None
