from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints

from app.api.dependencies import Profile, database, profile
from app.fleet.history import overview, quarantine, vehicle_history

router = APIRouter(prefix="/fleet")


class QuarantineChange(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=400)] | None


@router.get("")
def list_fleet(user: Profile = Depends(profile), conn=Depends(database)):
    return overview(conn, user.fleet_id)


@router.get("/{vehicle_id}")
def detail(vehicle_id: str, user: Profile = Depends(profile), conn=Depends(database)):
    result = vehicle_history(conn, user.fleet_id, vehicle_id)
    if result is None:
        raise HTTPException(404, "Машина не найдена.")
    return result


@router.post("/{vehicle_id}/quarantine")
def change_quarantine(
    vehicle_id: str, body: QuarantineChange, user: Profile = Depends(profile), conn=Depends(database),
):
    if not user.chief:
        raise HTTPException(403, "Карантин подтверждает главный механик.")
    if not quarantine(conn, user.fleet_id, vehicle_id, body.reason, user.owner):
        raise HTTPException(404, "Машина не найдена.")
    return vehicle_history(conn, user.fleet_id, vehicle_id)
