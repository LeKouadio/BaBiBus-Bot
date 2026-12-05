"""Modèles SQLAlchemy de BaBiBus-Bot.

Importer ce paquet enregistre tous les modèles dans ``Base.metadata`` :
``from app.models import Stop, BusLine, LineStop, GtfsSource``.
"""

from app.models.bus_line import BusLine
from app.models.data_source import GtfsSource
from app.models.line_stop import LineStop
from app.models.stop import Stop

__all__ = [
    "Stop",
    "BusLine",
    "LineStop",
    "GtfsSource",
]
