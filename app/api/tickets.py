from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StrictBool, StringConstraints

from app.api.dependencies import Profile, database, profile
from app.api.sessions import (
    Version, dialog_response, get_dialog, prepare_draft, require_ticket_diagnosis, run_graph, ticket_evidence,
)
from app.tickets import service

router = APIRouter(prefix="/dialogs/{dialog_id}/ticket")
Entry = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]


class Edit(Version):
    conclusion: Entry
    urgency: Literal["high", "medium", "low"]
    operations: list[Entry] = Field(max_length=20)
    spare_parts: list[Entry] = Field(max_length=20)


class Confirm(Version):
    warning_acknowledged: StrictBool = False
    dialog_version: int | None = Field(default=None, ge=1)


def require_ticket(ticket):
    if ticket is None:
        raise HTTPException(404, "Черновик не найден.")
    return ticket


@router.get("")
def ticket(dialog_id: UUID, user: Profile = Depends(profile), conn=Depends(database)):
    row = get_dialog(conn, user, dialog_id)
    return require_ticket(service.get(conn, user.fleet_id, row["vehicle_id"], row["session_id"]))


@router.post("")
def prepare(
    dialog_id: UUID, body: Version, request: Request, user: Profile = Depends(profile),
):
    with request.app.state.pool.connection() as conn:
        row = get_dialog(conn, user, dialog_id)
        if row["pending"] or body.version != row["version"]:
            raise HTTPException(409, "Дождитесь актуального результата проверки.")
        require_ticket_diagnosis(row)
    run_graph(request.app, row, "ticket", request.state.trace_id)
    with request.app.state.pool.connection() as conn, conn.transaction():
        row = get_dialog(conn, user, dialog_id, locked=True)
        if row["pending"] or body.version != row["version"]:
            raise HTTPException(409, "Диалог обновился. Откройте актуальную версию.")
        prepare_draft(conn, row)
        return dialog_response(conn, row)


@router.patch("")
def edit(dialog_id: UUID, body: Edit, user: Profile = Depends(profile), conn=Depends(database)):
    row = get_dialog(conn, user, dialog_id)
    require_ticket_diagnosis(row)
    return service.edit(
        conn, user.fleet_id, row["vehicle_id"], row["session_id"], body.version,
        **body.model_dump(exclude={"version"}),
    )


@router.post("/confirm")
def confirm(dialog_id: UUID, body: Confirm, request: Request,
            user: Profile = Depends(profile), conn=Depends(database)):
    with conn.transaction():
        row = get_dialog(conn, user, dialog_id, locked=True)
        if row["pending"]:
            raise HTTPException(422, "Дождитесь результата диагностики текущего диалога.")
        diagnosis = require_ticket_diagnosis(row)
        if diagnosis["signal_quality"] == "warning":
            if not body.warning_acknowledged:
                raise HTTPException(422, "Подтвердите, что учли предупреждение о помехах в записи.")
            if body.dialog_version != row["version"]:
                raise HTTPException(409, "Диалог обновился. Прочитайте предупреждение и подтвердите снова.")
        anomaly_type = diagnosis["anomaly_type"]
        return service.confirm(
            conn, user.fleet_id, row["vehicle_id"], row["session_id"], body.version,
            anomaly_type=anomaly_type, trace_id=request.state.trace_id, evidence=ticket_evidence(row, anomaly_type),
        )


@router.post("/cancel")
def cancel(dialog_id: UUID, body: Version, user: Profile = Depends(profile), conn=Depends(database)):
    row = get_dialog(conn, user, dialog_id)
    return service.cancel(conn, user.fleet_id, row["vehicle_id"], row["session_id"], body.version)
