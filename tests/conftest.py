"""Fixtures communes : bases isolées, clés étrangères actives.

Aucun test ne touche à ``babibus.db``.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.connection import build_engine, register_sqlite_pragmas

# L'import enregistre tous les modèles dans Base.metadata.
from app.models import BusLine, GtfsSource, LineStop, Stop  # noqa: F401


@pytest.fixture
def engine():
    """Base SQLite en mémoire, clés étrangères activées."""

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    register_sqlite_pragmas(engine)
    Base.metadata.create_all(bind=engine)

    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def db(engine):
    """Session liée à la base en mémoire."""

    session = sessionmaker(bind=engine, autoflush=False)()

    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def file_engine(tmp_path):
    """Base SQLite sur fichier (migrations, scénarios multi-connexions)."""

    path = tmp_path / "babibus_test.db"
    engine = build_engine(f"sqlite:///{path.as_posix()}")

    try:
        yield engine
    finally:
        engine.dispose()
