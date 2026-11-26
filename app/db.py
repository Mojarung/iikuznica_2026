from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import Settings
from app.fleet.seed import read_fleet, seed_fleet

SEED = Path("vendor/neurodvs/data/vehicles.json")


def open_pool(settings: Settings) -> ConnectionPool:
    return ConnectionPool(
        settings.database_url, min_size=1, max_size=10, timeout=5, open=False,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
    )


def migrate(connection):
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(12126264)")
        connection.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
        )""")
        for migration in sorted(Path("migrations").glob("*.sql")):
            if connection.execute(
                "INSERT INTO schema_migrations (name) VALUES (%s) ON CONFLICT DO NOTHING RETURNING name",
                (migration.name,),
            ).fetchone():
                connection.execute(migration.read_text(encoding="utf-8"))


def bootstrap(pool: ConnectionPool):
    with pool.connection() as connection:
        migrate(connection)
        vehicles = read_fleet(SEED)
        for fleet_id in ("demo", "training"):
            seed_fleet(connection, fleet_id, vehicles)
