"""Connexion SQLite du projet BaBiBus-Bot.

Le chemin de la base est configurable via la variable d'environnement
``BABIBUS_DB_PATH`` (absolu, ou relatif à la racine du projet). Le fichier
``.env`` à la racine du projet est chargé s'il existe.

Toutes les connexions de l'application activent les mêmes PRAGMA :
clés étrangères, busy_timeout, WAL (journalisation concurrente).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

# Racine du projet (le dossier qui contient app/)
BASE_DIR = Path(__file__).resolve().parents[2]

load_dotenv(BASE_DIR / ".env")

# Fichier de la base de données SQLite (surchargeable par BABIBUS_DB_PATH)
DEFAULT_DATABASE_PATH = BASE_DIR / "babibus.db"

# PRAGMA appliqués à chaque nouvelle connexion.
# busy_timeout évite les "database is locked" quand l'import et le bot
# écrivent en même temps ; WAL autorise lectures et écritures simultanées.
SQLITE_PRAGMAS = (
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
)


def resolve_database_path() -> Path:
    """Retourne le chemin de la base configuré pour l'application."""

    configured = os.getenv("BABIBUS_DB_PATH")

    if not configured:
        return DEFAULT_DATABASE_PATH

    path = Path(configured).expanduser()

    if not path.is_absolute():
        path = BASE_DIR / path

    return path


DATABASE_PATH = resolve_database_path()
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"


def register_sqlite_pragmas(engine: Engine) -> Engine:
    """Active les PRAGMA SQLite sur chaque connexion du moteur."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()

        try:
            for pragma in SQLITE_PRAGMAS:
                cursor.execute(pragma)
        finally:
            cursor.close()

    return engine


def build_engine(
    database_url: str = DATABASE_URL,
    *,
    echo: bool = False,
) -> Engine:
    """Construit un moteur SQLite configuré (tests, outils, application)."""

    engine = create_engine(
        database_url,
        connect_args={
            "check_same_thread": False,
            "timeout": 15,
        },
        echo=echo,
    )

    return register_sqlite_pragmas(engine)


# Création du moteur SQLAlchemy de l'application
engine = build_engine(echo=False)

# Gestion des sessions
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


# Dépendance réutilisable par FastAPI
def get_db():
    """Fournit une session SQLAlchemy et la ferme en fin de requête.

    En cas d'exception, la transaction en cours est annulée : une requête
    qui échoue ne laisse jamais d'écriture partielle derrière elle.
    """

    db: Session = SessionLocal()

    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
