from datetime import datetime
from itertools import takewhile

from app.integrations.ml import diagnosis_conflict


def present_check(check, profile):
    if conflict := diagnosis_conflict(check, profile["engine_model"], profile.get("fuel")):
        return check | {"model_conflict": conflict}
    return check


def overview(connection, fleet_id, vehicle_id=None):
    rows = connection.execute(
        """SELECT v.vehicle_id, v.profile, q.reason AS quarantine_reason, sessions.measurements, ticket.urgency
           FROM vehicles v
           LEFT JOIN quarantines q USING (fleet_id, vehicle_id)
           LEFT JOIN LATERAL (
               SELECT jsonb_agg(fixture ORDER BY checked_at DESC, session_id) AS measurements
               FROM vehicle_sessions
               WHERE fleet_id = v.fleet_id AND vehicle_id = v.vehicle_id
           ) sessions ON true
           LEFT JOIN LATERAL (
               SELECT urgency FROM tickets
               WHERE fleet_id = v.fleet_id AND vehicle_id = v.vehicle_id
                 AND state IN ('queued', 'sending', 'registered', 'review')
               ORDER BY CASE urgency WHEN 'high' THEN 3 WHEN 'medium' THEN 2 ELSE 1 END DESC,
                        updated_at DESC LIMIT 1
           ) ticket ON true
           WHERE v.fleet_id = %s AND (%s::text IS NULL OR v.vehicle_id = %s)""",
        (fleet_id, vehicle_id, vehicle_id),
    ).fetchall()
    vehicles = []
    counts = dict(normal=0, attention=0, quarantine=0)
    for row in rows:
        profile = row["profile"]
        measurements = [present_check(check, profile) for check in (row["measurements"] or [])]
        latest = measurements[0] if measurements else None
        repeated = sum(1 for _ in takewhile(lambda s: s["status"] == "anomaly" and not s.get("model_conflict"),
                                             measurements))
        if row["quarantine_reason"]:
            category, reason = "quarantine", row["quarantine_reason"]
        elif not latest or latest["status"] == "check_failed":
            category, reason = "attention", "Повторить запись"
        elif latest.get("model_conflict"):
            category, reason = "attention", "Ошибка модели · повторить проверку"
        elif latest["status"] == "anomaly":
            category, reason = "attention", latest["anomaly_title"] or "Нужна дефектовка"
        else:
            category, reason = "normal", "Последняя запись в норме"
        counts[category] += 1
        vehicles.append({
            **profile,
            "display_model": profile["model"] or f"{profile['make']} · {profile['engine_model']}",
            "category": category, "reason": reason, "latest": latest,
            "priority": row["urgency"], "consecutive_anomalies": repeated,
        })
    priority = {None: 0, "low": 1, "medium": 2, "high": 3}
    vehicles.sort(key=lambda v: (
        v["category"] != "quarantine",
        -priority[v["priority"]],
        -v["consecutive_anomalies"],
        -datetime.fromisoformat(v["latest"]["checked_at"]).timestamp() if v["latest"] else 0,
        v["vehicle_id"],
    ))
    return {"counts": counts, "vehicles": vehicles}


def vehicle_history(connection, fleet_id, vehicle_id):
    vehicles = overview(connection, fleet_id, vehicle_id)["vehicles"]
    if not vehicles:
        return None
    vehicle = vehicles[0]
    sessions = connection.execute(
        """SELECT fixture FROM vehicle_sessions WHERE fleet_id = %s AND vehicle_id = %s
           ORDER BY checked_at DESC, session_id""", (fleet_id, vehicle_id),
    ).fetchall()
    tickets = connection.execute(
        """SELECT id, session_id, state, urgency, external_id, created_at, updated_at
           FROM tickets WHERE fleet_id = %s AND vehicle_id = %s ORDER BY created_at DESC""",
        (fleet_id, vehicle_id),
    ).fetchall()
    return {"vehicle": vehicle, "sessions": [present_check(row["fixture"], vehicle) for row in sessions],
            "tickets": tickets}


def quarantine(connection, fleet_id, vehicle_id, reason, author):
    with connection.transaction():
        row = connection.execute(
            """INSERT INTO quarantines (fleet_id, vehicle_id, reason, author)
               SELECT fleet_id, vehicle_id, %s, %s FROM vehicles WHERE fleet_id = %s AND vehicle_id = %s
               ON CONFLICT (fleet_id, vehicle_id) DO UPDATE
               SET reason = EXCLUDED.reason, author = EXCLUDED.author, changed_at = now()
               RETURNING vehicle_id""",
            (reason, author, fleet_id, vehicle_id),
        ).fetchone()
        if row:
            connection.execute(
                """INSERT INTO fleet_versions (fleet_id, version) VALUES (%s, 1)
                   ON CONFLICT (fleet_id) DO UPDATE SET version = fleet_versions.version + 1""",
                (fleet_id,),
            )
        return row is not None
