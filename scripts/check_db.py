
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

connection = sqlite3.connect(PROJECT_ROOT / "babibus.db")

cursor = connection.cursor()

cursor.execute("""
    SELECT name
    FROM sqlite_master
    WHERE type = 'table'
    ORDER BY name
""")

tables = cursor.fetchall()

print("Tables présentes dans la base :")

for table in tables:
    print("-", table[0])

connection.close()
