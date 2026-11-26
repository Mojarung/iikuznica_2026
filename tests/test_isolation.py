from pathlib import Path

from fastapi.testclient import TestClient


def test_cross_fleet_dialog_source_draft_and_two_tabs(pg):
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    with pg.connection() as connection:
        for fleet_id in ("demo", "training"):
            seed_fleet(connection, fleet_id, read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    with TestClient(create_app(pool=pg, knowledge=object())) as client:
        body = {"vehicle_id": "B418HK98", "session_id": "S-0009"}
        one = client.post("/api/dialogs", json=body).json()
        two = client.post("/api/dialogs", json=body).json()
        assert one["dialog_id"] != two["dialog_id"]
        history = client.get("/api/dialogs").json()
        assert [item["dialog_id"] for item in history["items"]] == [two["dialog_id"], one["dialog_id"]]
        assert client.get("/api/dialogs?offset=1").json()["items"] == history["items"][1:]
        for other in ("training", "chief"):
            assert client.get("/api/dialogs", headers={"X-Demo-Profile": other}).json()["items"] == []
        url = f"/api/dialogs/{one['dialog_id']}"
        assert client.get(url).status_code == 200
        foreign = {"X-Demo-Profile": "training"}
        for suffix in ("", "/sources/page-31/page", "/ticket"):
            assert client.get(url + suffix, headers=foreign).status_code == 404
        assert client.post(url + "/ticket/confirm", headers=foreign, json={"version": 1}).status_code == 404
        assert client.post("/api/dialogs", json={**body, "vehicle_id": "P456AT178"}).status_code == 404
        assert client.get(url).json() == one
