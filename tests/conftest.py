import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool
from psycopg.rows import dict_row


@pytest.fixture
def pg():
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("set TEST_DATABASE_URL to run PostgreSQL tests in an isolated schema")
    from app.db import migrate

    schema_name = f"test_{uuid4().hex}"
    schema = sql.Identifier(schema_name)
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            with ConnectionPool(dsn, min_size=1, max_size=5, kwargs={
                "autocommit": True, "row_factory": dict_row, "prepare_threshold": None,
                "options": f"-c search_path={schema_name}",
            }) as pool:
                with pool.connection() as connection:
                    migrate(connection)
                yield pool
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
