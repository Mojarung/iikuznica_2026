CREATE TABLE IF NOT EXISTS tickets (
    id uuid PRIMARY KEY,
    fleet_id text NOT NULL,
    vehicle_id text NOT NULL,
    session_id text NOT NULL,
    anomaly_type text NOT NULL CHECK (anomaly_type ~ '^F(0[1-9]|1[0-4])$'),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    state text NOT NULL DEFAULT 'draft'
        CHECK (state IN ('draft', 'queued', 'sending', 'registered', 'rejected', 'review', 'canceled')),
    conclusion text NOT NULL,
    urgency text NOT NULL CHECK (urgency IN ('low', 'medium', 'high')),
    operations jsonb NOT NULL,
    spare_parts jsonb NOT NULL,
    references_data jsonb NOT NULL,
    external_id text,
    outcome_reason text,
    confirmed_at timestamptz,
    sending_until timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fleet_id, vehicle_id, session_id),
    FOREIGN KEY (fleet_id, vehicle_id, session_id)
        REFERENCES vehicle_sessions (fleet_id, vehicle_id, session_id),
    CHECK ((state = 'sending') = (sending_until IS NOT NULL)),
    CHECK ((state = 'registered') = (external_id IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS tickets_sending ON tickets (sending_until) WHERE state = 'sending';

CREATE TABLE IF NOT EXISTS ticket_outbox (
    id uuid PRIMARY KEY,
    ticket_id uuid NOT NULL REFERENCES tickets (id),
    ticket_version integer NOT NULL,
    trace_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    lease_until timestamptz,
    lease_token uuid,
    UNIQUE (ticket_id, ticket_version)
);

CREATE INDEX IF NOT EXISTS ticket_outbox_ready
    ON ticket_outbox (created_at) WHERE published_at IS NULL;
