CREATE TABLE IF NOT EXISTS vehicles (
    fleet_id text NOT NULL,
    vehicle_id text NOT NULL,
    profile jsonb NOT NULL,
    PRIMARY KEY (fleet_id, vehicle_id)
);
CREATE TABLE IF NOT EXISTS vehicle_sessions (
    fleet_id text NOT NULL,
    vehicle_id text NOT NULL,
    session_id text NOT NULL,
    checked_at timestamptz NOT NULL,
    fixture jsonb NOT NULL,
    PRIMARY KEY (fleet_id, vehicle_id, session_id),
    FOREIGN KEY (fleet_id, vehicle_id) REFERENCES vehicles (fleet_id, vehicle_id)
);
CREATE INDEX IF NOT EXISTS vehicle_session_history
    ON vehicle_sessions (fleet_id, vehicle_id, checked_at DESC, session_id);
