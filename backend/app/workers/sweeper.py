"""Periodic maintenance: heartbeat timeouts, offer expiry, search expiry, orphaned rides.

Every API instance runs this loop, but a Postgres advisory lock lets only one do the work per tick.
"""

import asyncio
import logging

from sqlalchemy import func, select

from app.container import Container

logger = logging.getLogger(__name__)

_ADVISORY_LOCK_KEY = 74_210_001


async def sweep_once(container: Container) -> None:
    async with container.sessionmaker() as session:
        drivers = container.drivers(session)
        await drivers.sweep_availability()
        await drivers.rides.expire_due_offers()
        await drivers.rides.expire_stale_searches()
        await drivers.rides.redispatch_orphans()


async def _locked_sweep(container: Container) -> None:
    async with container.engine.connect() as raw:
        connection = await raw.execution_options(isolation_level="AUTOCOMMIT")
        if not await connection.scalar(select(func.pg_try_advisory_lock(_ADVISORY_LOCK_KEY))):
            return
        try:
            await sweep_once(container)
        finally:
            await connection.scalar(select(func.pg_advisory_unlock(_ADVISORY_LOCK_KEY)))


async def run_sweeper(container: Container, stop: asyncio.Event) -> None:
    interval = container.settings.sweeper_interval_seconds
    logger.info("sweeper started", extra={"interval_s": interval})
    while not stop.is_set():
        try:
            await _locked_sweep(container)
        except Exception:
            logger.exception("sweeper tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
    logger.info("sweeper stopped")
