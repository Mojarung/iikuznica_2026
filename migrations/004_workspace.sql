CREATE TABLE dialogs (
    dialog_id uuid PRIMARY KEY,
    fleet_id text NOT NULL,
    owner text NOT NULL,
    vehicle_id text NOT NULL,
    session_id text NOT NULL,
    version integer NOT NULL DEFAULT 1,
    messages jsonb NOT NULL DEFAULT '[]',
    diagnosis jsonb,
    pending boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (fleet_id, vehicle_id, session_id)
        REFERENCES vehicle_sessions (fleet_id, vehicle_id, session_id)
);

CREATE TABLE quarantines (
    fleet_id text NOT NULL,
    vehicle_id text NOT NULL,
    reason text,
    author text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (fleet_id, vehicle_id),
    FOREIGN KEY (fleet_id, vehicle_id) REFERENCES vehicles (fleet_id, vehicle_id)
);

CREATE TABLE fleet_versions (
    fleet_id text PRIMARY KEY,
    version bigint NOT NULL DEFAULT 0
);
