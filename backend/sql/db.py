"""PostgreSQL connection and query helpers (SQLAlchemy Core on asyncpg).

Usage:
    row = await fetch_one(select(users).where(users.c.id == uid))
    rows = await fetch_all(select(transactions).where(...))
    n = await execute(update(goals).where(...).values(...))   # returns rowcount
    async with transaction() as conn:                         # all-or-nothing
        await conn.execute(...)

Inside `transaction()` every helper call (in any sql module) without an explicit `conn`
joins that transaction, so a block of ordinary calls is all-or-nothing and sees its own
writes (used by the per-user money lock). Nested `transaction()` blocks become savepoints.
Don't run queries concurrently (asyncio.gather) inside a transaction: it is one connection.

Inside `shared_reads()` the reads without a `conn` share one connection, one at a time, without a transaction: for a
request that makes many small reads. Writes there still take a connection of their own.

Rows come back as plain dicts (column -> value); sql.docs converts them to the
document shapes the rest of the backend already uses.
"""
import asyncio
import os
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, AsyncIterator, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import cast, column, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine


def _async_url(url: str) -> str:
    """Accept Render/Heroku style postgres:// URLs and force the asyncpg driver."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


_engine: Optional[AsyncEngine] = None
# The connection of the transaction() block the current task is in, if any.
_current: ContextVar[Optional[AsyncConnection]] = ContextVar("sql_current_transaction", default=None)


class _SharedReads:
    """The connection of one shared_reads() block; `conn` is None once the block has ended (or the connection broke)."""

    def __init__(self, conn: AsyncConnection):
        self.conn: Optional[AsyncConnection] = conn
        self.lock = asyncio.Lock()  # one connection runs one query at a time


# The shared_reads() block the current task is in (or was started in), if any.
_shared: ContextVar[Optional[_SharedReads]] = ContextVar("sql_shared_reads", default=None)


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = os.getenv("DATABASE_URL")
        if not url:
            raise RuntimeError("DATABASE_URL is not set")
        # 20 connections at most, all kept open once made. An overflow connection is closed as soon as it is given back,
        # so with 10 + 10 a burst opened new ones again and again, and that was most of its waiting. More than 20 is
        # not free: Postgres allows 50 in all, and a deploy's migration and pg_dump run beside the server.
        # (Not a setting: one left over from the old hosting would undo this without a word.)
        _engine = create_async_engine(
            _async_url(url),
            pool_size=20,
            max_overflow=0,
            pool_pre_ping=True,   # survive Render restarts / idle disconnects
            pool_recycle=1800,
        )
    return _engine


async def dispose_engine() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


def given_rows(name: str, columns: Mapping[str, Any], rows: Sequence[Sequence[Any]]):
    """`rows` (one value per column) as a table a query can join: a set of subjects asked about in one query. columns:
    {name: type}. Each column is sent as one array, so the statement is the same however many rows there are."""
    arrays = [cast([row[i] for row in rows], ARRAY(type_)) for i, type_ in enumerate(columns.values())]
    return (func.unnest(*arrays).table_valued(*(column(c, type_) for c, type_ in columns.items()), name=name)
            .render_derived())


def _as_dict(row) -> Dict[str, Any]:
    return dict(row._mapping)


async def _read(stmt, conn: Optional[AsyncConnection], take: Callable[[CursorResult], Any]) -> Any:
    """take(the result) of a read on, in this order: the given connection, the transaction() the task is in, the
    connection of the shared_reads() block it is in, a connection of its own."""
    conn = conn or _current.get()
    if conn is not None:
        return take(await conn.execute(stmt))
    shared = _shared.get()
    if shared is not None:
        async with shared.lock:
            c = shared.conn  # None: the block ended while this task waited, or before it asked
            if c is not None:
                try:
                    return take(await c.execute(stmt))
                except BaseException:
                    if c.closed or c.invalidated:  # lost, or cut off by a cancelled read: the rest go the normal way
                        shared.conn = None
                    raise
    async with get_engine().connect() as c:
        return take(await c.execute(stmt))


def _first(result: CursorResult) -> Optional[Dict[str, Any]]:
    row = result.first()
    return _as_dict(row) if row is not None else None


async def fetch_one(stmt, conn: Optional[AsyncConnection] = None) -> Optional[Dict[str, Any]]:
    return await _read(stmt, conn, _first)


async def fetch_all(stmt, conn: Optional[AsyncConnection] = None) -> List[Dict[str, Any]]:
    return await _read(stmt, conn, lambda result: [_as_dict(r) for r in result.all()])


async def fetch_tuples(stmt, conn: Optional[AsyncConnection] = None) -> Tuple[Tuple[str, ...], List[Any]]:
    """The column names and the bare rows, for a read of very many rows: making their dicts takes longer than reading
    them and holds the event loop up, so the caller does it in a thread."""
    return await _read(stmt, conn, lambda result: (tuple(result.keys()), result.all()))


async def fetch_value(stmt, conn: Optional[AsyncConnection] = None) -> Any:
    return await _read(stmt, conn, lambda result: result.scalar())


async def execute(stmt, conn: Optional[AsyncConnection] = None) -> int:
    """Run a write in its own transaction (or the given one); returns the affected row count."""
    conn = conn or _current.get()
    if conn is not None:
        return (await conn.execute(stmt)).rowcount
    async with get_engine().begin() as c:
        return (await c.execute(stmt)).rowcount


async def write_returning(stmt, conn: Optional[AsyncConnection] = None) -> Optional[Dict[str, Any]]:
    """Run an INSERT/UPDATE/DELETE ... RETURNING and return the first row (or None)."""
    conn = conn or _current.get()
    if conn is not None:
        row = (await conn.execute(stmt)).first()
        return _as_dict(row) if row is not None else None
    async with get_engine().begin() as c:
        row = (await c.execute(stmt)).first()
        return _as_dict(row) if row is not None else None


def in_transaction() -> bool:
    """True when the current task is inside a transaction() block."""
    return _current.get() is not None


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncConnection]:
    """All-or-nothing unit of work: commits on success, rolls back on any exception.
    Inside an outer transaction() it is a savepoint of that transaction."""
    outer = _current.get()
    if outer is not None:
        async with outer.begin_nested():
            yield outer
        return
    async with get_engine().begin() as conn:
        token = _current.set(conn)
        try:
            yield conn
        finally:
            _current.reset(token)


@asynccontextmanager
async def shared_reads() -> AsyncIterator[None]:
    """One pooled connection for all the reads of the block, in AUTOCOMMIT: a read is one round trip instead of the
    four of a connection of its own (ping, BEGIN, the query, ROLLBACK).

    Not a transaction: each read sees what is committed when it runs, a failed one doesn't spoil the next, and
    in_transaction() stays False. asyncio.gather inside is safe (the reads take turns). A task that outlives the block
    reads the normal way. Inside a transaction(), or another shared_reads(), it adds nothing.

    Don't write in the block: a write takes a second connection while the block holds the first, so as many blocks at
    once as the pool is large would wait for each other."""
    outer = _shared.get()
    if _current.get() is not None or (outer is not None and outer.conn is not None):
        yield
        return
    async with get_engine().connect() as conn:
        # The pool puts the isolation level back when the connection is returned.
        shared = _SharedReads(await conn.execution_options(isolation_level="AUTOCOMMIT"))
        token = _shared.set(shared)
        try:
            yield
        finally:
            _shared.reset(token)
            async with shared.lock:  # a read still running (a task the block did not wait for) ends first
                shared.conn = None
