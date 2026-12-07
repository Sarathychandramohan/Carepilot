"""
D:\\CarePilotAI\\backend\\app\\db\\session.py

Dual-database session and engine management for CarePilot AI:
  - engine / SessionLocal / get_db:
      Live operational database (`carepilot_consultations`) storing portal users,
      consultations, multi-turn replies, appointments, and patient documents.
  - ehr_engine / EhrSessionLocal / get_ehr_db:
      Strictly read-only connection to the Synthea EHR & KB corpus database
      (`carepilot_v3`), ensuring live app conversations never overwrite or
      mutate the patient EHR dataset or historical eval runs.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.core.settings import settings

# Live App / Consultations Database (read/write)
engine = create_engine(
    settings.consult_db_url,
    pool_pre_ping=True,
    echo=False,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

# Read-only Synthea EHR & KB Database (never mutated by app traffic)
_ehr_connect_args = (
    {"options": "-c default_transaction_read_only=on"}
    if settings.db_url.startswith("postgresql")
    else {}
)

ehr_engine = create_engine(
    settings.db_url,
    connect_args=_ehr_connect_args,
    pool_pre_ping=True,
    echo=False,
)

EhrSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=ehr_engine,
)


def get_db():
    """Dependency yielding a session bound to the live consultations database."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_ehr_db():
    """Dependency yielding a read-only session bound to the Synthea EHR database."""
    db = EhrSessionLocal()
    try:
        yield db
    finally:
        db.close()
