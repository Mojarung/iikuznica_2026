from pathlib import Path

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field

from app.integrations.ml import Diagnosis


class Session(Diagnosis):
    checked_at: AwareDatetime
    audio_url: str | None = Field(default=None, max_length=2048, exclude_if=lambda value: value is None)


class Vehicle(BaseModel):
    vehicle_id: str
    garage_no: str
    make: str
    model: str | None
    vehicle_type: str
    engine_model: str
    fuel: str
    sessions: list[Session]

    @property
    def display_model(self) -> str:
        return self.model or f"{self.make} · {self.engine_model}"


class FleetFile(BaseModel):
    vehicles: list[Vehicle]


def read_fleet(path: Path) -> list[Vehicle]:
    vehicles = FleetFile.model_validate_json(path.read_bytes()).vehicles
    if len({vehicle.vehicle_id for vehicle in vehicles}) != len(vehicles):
        raise ValueError("duplicate vehicle ID")
    for vehicle in vehicles:
        if len({session.session_id for session in vehicle.sessions}) != len(vehicle.sessions):
            raise ValueError("duplicate session ID within vehicle")
        if any(session.vehicle_id != vehicle.vehicle_id for session in vehicle.sessions):
            raise ValueError("session belongs to another vehicle")
    return vehicles


def seed_fleet(connection, fleet_id: str, vehicles: list[Vehicle]):
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO vehicles (fleet_id, vehicle_id, profile)
               VALUES (%s, %s, %s) ON CONFLICT (fleet_id, vehicle_id)
               DO UPDATE SET profile = EXCLUDED.profile""",
            [(fleet_id, v.vehicle_id, Jsonb(v.model_dump(mode="json", exclude={"sessions"})))
             for v in vehicles],
        )
        cursor.executemany(
            """INSERT INTO vehicle_sessions (fleet_id, vehicle_id, session_id, checked_at, fixture)
               VALUES (%s, %s, %s, %s, %s) ON CONFLICT (fleet_id, vehicle_id, session_id)
               DO UPDATE SET checked_at = EXCLUDED.checked_at, fixture = EXCLUDED.fixture""",
            [(fleet_id, v.vehicle_id, s.session_id, s.checked_at, Jsonb(s.model_dump(mode="json")))
             for v in vehicles for s in v.sessions],
        )
