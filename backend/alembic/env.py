"""
Alembic environment for CarePilot AI's operational consultations database.

Strictly targets `carepilot_consultations` (or an explicit `CAREPILOT_ALEMBIC_URL`
test/staging database) and refuses to run migrations against the read-only
Synthea EHR database (`carepilot_v3`).
"""
from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import MetaData, engine_from_config, pool
from sqlalchemy.engine import make_url

from backend.app.core.secrets import apply_runtime_secrets
from backend.app.core.settings import settings
from backend.app.db.models_v3 import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Tables owned by carepilot_consultations (excludes read-only EHR tables in carepilot_v3)
CONSULTATION_TABLES = frozenset({
    "users",
    "consultations",
    "consultation_replies",
    "appointments",
    "patient_documents",
})


def _consultations_metadata() -> MetaData:
    """Build filtered MetaData containing only consultations-DB tables (no cross-DB EHR FKs)."""
    return Base.metadata


target_metadata = _consultations_metadata()


def include_object(object_, name, type_, reflected, compare_to):
    if type_ == "table":
        return name in CONSULTATION_TABLES
    if type_ == "foreign_key_constraint":
        referred = getattr(object_, "referred_table", None)
        if referred is not None and referred.name not in CONSULTATION_TABLES:
            return False
        elements = getattr(object_, "elements", None) or ()
        for elem in elements:
            target_fullname = getattr(elem, "target_fullname", "") or ""
            if "." in target_fullname and target_fullname.split(".", 1)[0] not in CONSULTATION_TABLES:
                return False
    if hasattr(object_, "table") and object_.table is not None:
        return object_.table.name in CONSULTATION_TABLES
    return True


def resolve_migration_url() -> str:
    apply_runtime_secrets(settings)
    raw_url = (
        os.environ.get("CAREPILOT_ALEMBIC_URL", "").strip()
        or config.get_main_option("sqlalchemy.url")
        or settings.consult_db_url
    )
    url = make_url(raw_url)
    db_name = (url.database or "").strip()
    if db_name == (settings.db_name or "carepilot_v3"):
        raise RuntimeError(
            f"SAFETY: Refusing to run Alembic migrations against read-only EHR database '{db_name}'. "
            "Target carepilot_consultations (or a disposable test DB) instead."
        )
    if url.drivername == "postgresql":
        try:
            import psycopg  # noqa: F401
            url = url.set(drivername="postgresql+psycopg")
        except ImportError:
            url = url.set(drivername="postgresql+psycopg2")
    return url.render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    url = resolve_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = resolve_migration_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
