import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mock_ml.app import app as ml_app
from mock_toir.app import app as toir_app

ROOT = Path("vendor/neurodvs")


@pytest.mark.parametrize(("name", "app"), [("ml", ml_app), ("toir", toir_app)])
def test_openapi_matches_delivery(name, app):
    with TestClient(app) as client:
        assert client.get("/openapi.json").json() == json.loads(
            (ROOT / f"openapi_{name}.json").read_text(encoding="utf-8")
        )


@pytest.mark.parametrize(("vehicle_id", "session_id", "status"), [
    ("B418HK98", "S-0009", "anomaly"),
    ("P456AT178", "S-0002", "normal"),
    ("P456AT178", "S-0003", "check_failed"),
    ("P456AT178", "S-0009", "missing"),
])
def test_diagnosis_for_selected_pair(vehicle_id, session_id, status):
    from app.integrations.ml import DiagnosisError, diagnose

    with TestClient(ml_app, base_url="http://replacement-ml") as client:
        if status == "missing":
            with pytest.raises(DiagnosisError) as error:
                diagnose(client, "http://replacement-ml", vehicle_id, session_id)
            assert error.value.status == 404
        else:
            result = diagnose(client, "http://replacement-ml", vehicle_id, session_id)
            assert result.status == status
            assert result.vehicle_id == vehicle_id
            assert result.session_id == session_id


def test_import_preserves_unique_pairs_timezone_and_missing_model():
    from app.fleet.seed import read_fleet

    fleet = read_fleet(ROOT / "data/vehicles.json")
    assert len(fleet) == 50
    assert sum(len(vehicle.sessions) for vehicle in fleet) == 195
    assert all(session.checked_at.utcoffset().total_seconds() == 10800
               for vehicle in fleet for session in vehicle.sessions)
    assert {v.display_model for v in fleet if v.model is None} == {"МАЗ · ЯМЗ-536"}


def test_postgres_seed_is_idempotent(pg):
    from app.fleet.seed import read_fleet, seed_fleet

    vehicles = read_fleet(ROOT / "data/vehicles.json")
    with pg.connection() as connection:
        for _ in range(2):
            seed_fleet(connection, "contract", vehicles)
        assert connection.execute(
            "SELECT count(*) AS total FROM vehicles WHERE fleet_id = 'contract'"
        ).fetchone()["total"] == 50
        assert connection.execute(
            "SELECT count(*) AS total FROM vehicle_sessions WHERE fleet_id = 'contract'"
        ).fetchone()["total"] == 195
