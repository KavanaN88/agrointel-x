"""PostgreSQL access through a psycopg3 connection pool. Every query is parameterised."""
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import settings

pool: Optional[ConnectionPool] = None


def init_pool() -> None:
    global pool
    if pool is None:
        pool = ConnectionPool(settings.database_url, min_size=1, max_size=10,
                              kwargs={"row_factory": dict_row}, open=True)
        pool.wait(timeout=15)


def close_pool() -> None:
    global pool
    if pool is not None:
        pool.close()
        pool = None


@contextmanager
def transaction() -> Iterator[Connection]:
    """One connection, committed on success and rolled back on error."""
    assert pool is not None, "database pool is not initialised"
    with pool.connection() as conn:
        yield conn


def q_all(sql: str, params: Any = None) -> list[dict]:
    with transaction() as c:
        return c.execute(sql, params).fetchall()


def q_one(sql: str, params: Any = None) -> Optional[dict]:
    with transaction() as c:
        return c.execute(sql, params).fetchone()


def q_exec(sql: str, params: Any = None) -> int:
    with transaction() as c:
        return c.execute(sql, params).rowcount


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value)
