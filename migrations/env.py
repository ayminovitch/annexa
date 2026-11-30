import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import annexa.assessment.infrastructure.orm
import annexa.compliance.infrastructure.home_orm
import annexa.compliance.infrastructure.literacy_orm
import annexa.compliance.infrastructure.monitoring_orm
import annexa.compliance.infrastructure.orm
import annexa.compliance.infrastructure.suppliers_orm
import annexa.compliance.infrastructure.trust_orm
import annexa.drift.infrastructure.github
import annexa.evidence.infrastructure.orm
import annexa.identity.infrastructure.orm
import annexa.inventory.infrastructure.orm
import annexa.notifications.infrastructure.orm
import annexa.regulation.infrastructure.orm
import annexa.regulation.infrastructure.watch
import annexa.shared.infrastructure.audit
from annexa.config.settings import get_settings, normalise_database_url
from annexa.shared.infrastructure.database import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

_ = (
    annexa.assessment.infrastructure.orm,
    annexa.compliance.infrastructure.orm,
    annexa.shared.infrastructure.audit,
    annexa.drift.infrastructure.github,
    annexa.evidence.infrastructure.orm,
    annexa.identity.infrastructure.orm,
    annexa.inventory.infrastructure.orm,
    annexa.notifications.infrastructure.orm,
    annexa.regulation.infrastructure.orm,
)


def database_url() -> str:
    explicit = os.environ.get("MIGRATION_DATABASE_URL")
    return normalise_database_url(explicit) if explicit else get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = database_url()
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
