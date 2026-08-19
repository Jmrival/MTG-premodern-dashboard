"""Helper de consultas ad-hoc sobre premodern.db.

Pensado para usarse desde un notebook (ver notebooks/04_consultas.ipynb) o
desde cualquier script suelto. No reemplaza los módulos de analysis/ (que
tienen la lógica "oficial" que usa el dashboard) — es para exploración libre.

Uso típico:
    from db.query_helper import QueryHelper
    qh = QueryHelper("db/premodern.db")

    qh.tables()                          # ver qué tablas/vistas hay
    qh.schema("decks")                   # ver columnas de una tabla
    qh.q("SELECT * FROM decks LIMIT 5")  # SQL libre -> DataFrame

    # Atajos para lo más común:
    qh.deck_cards(123456)                # cartas de un mazo puntual
    qh.archetype_decks("Goblins", min_date="2026-01-01")
    qh.card_history("Lightning Bolt")    # evolución de precio
    qh.player_history("Juan Perez")
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd


class QueryHelper:
    def __init__(self, db_path: str = "db/premodern.db"):
        path = Path(db_path)
        if not path.exists():
            raise FileNotFoundError(f"No se encontró la DB en: {path.resolve()}")
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA foreign_keys=ON")

    # ── Utilidades generales ────────────────────────────────────────────
    def q(self, sql: str, params: list | tuple = ()) -> pd.DataFrame:
        """Ejecuta SQL libre y devuelve un DataFrame."""
        return pd.read_sql_query(sql, self.conn, params=params)

    def tables(self) -> pd.DataFrame:
        """Lista tablas y vistas disponibles."""
        return self.q(
            "SELECT type, name FROM sqlite_master "
            "WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' "
            "ORDER BY type, name"
        )

    def schema(self, table: str) -> pd.DataFrame:
        """Columnas de una tabla/vista puntual."""
        return self.q(f"PRAGMA table_info({table})")[["name", "type", "notnull", "pk"]]

    def counts(self) -> pd.DataFrame:
        """Cantidad de filas de las tablas principales — chequeo rápido de estado."""
        rows = []
        for t in ["tournaments", "decks", "cards", "deck_cards", "card_price_history"]:
            n = self.q(f"SELECT COUNT(*) AS n FROM {t}")["n"].iloc[0]
            rows.append({"tabla": t, "filas": n})
        return pd.DataFrame(rows)

    # ── Atajos de consulta ──────────────────────────────────────────────
    def deck_cards(self, deck_id: int, sideboard: bool | None = None) -> pd.DataFrame:
        """Lista de cartas (main + side) de un mazo puntual."""
        sql = """
            SELECT dc.card_name, dc.quantity, dc.is_sideboard,
                   c.type_line, c.mana_cost, c.cmc, c.price_usd
            FROM deck_cards dc
            JOIN cards c ON c.name = dc.card_name
            WHERE dc.deck_id = ?
        """
        params = [deck_id]
        if sideboard is not None:
            sql += " AND dc.is_sideboard = ?"
            params.append(int(sideboard))
        sql += " ORDER BY dc.is_sideboard, c.type_line, dc.card_name"
        return self.q(sql, params)

    def archetype_decks(self, archetype: str, min_date: str | None = None,
                         max_date: str | None = None, source: str | None = None,
                         country: str | None = None) -> pd.DataFrame:
        """Mazos de un arquetipo con filtros opcionales de fecha/fuente/país."""
        sql = """
            SELECT d.id AS deck_id, d.player_name, d.position, d.total_players,
                   d.date, t.name AS tournament, t.source, t.country, t.city
            FROM decks d
            JOIN tournaments t ON t.id = d.tournament_id
            WHERE d.archetype = ?
        """
        params: list = [archetype]
        if min_date:
            sql += " AND d.date >= ?"
            params.append(min_date)
        if max_date:
            sql += " AND d.date <= ?"
            params.append(max_date)
        if source:
            sql += " AND t.source = ?"
            params.append(source)
        if country:
            sql += " AND t.country = ?"
            params.append(country)
        sql += " ORDER BY d.date DESC"
        return self.q(sql, params)

    def card_history(self, card_name: str) -> pd.DataFrame:
        """Evolución histórica de precio de una carta."""
        return self.q(
            """SELECT fetched_at, price_usd FROM card_price_history
               WHERE card_name = ? ORDER BY fetched_at""",
            [card_name],
        )

    def card_info(self, card_name: str) -> pd.DataFrame:
        """Metadata completa de una carta (Scryfall)."""
        return self.q("SELECT * FROM cards WHERE name = ?", [card_name])

    def player_history(self, player_name: str) -> pd.DataFrame:
        """Historial de torneos jugados por un jugador."""
        return self.q(
            """SELECT d.date, t.name AS tournament, t.source, t.country,
                      d.archetype, d.position, d.total_players
               FROM decks d
               JOIN tournaments t ON t.id = d.tournament_id
               WHERE d.player_name = ?
               ORDER BY d.date DESC""",
            [player_name],
        )

    def cards_in_archetype(self, archetype: str, min_pct: float = 0.0,
                            sideboard: bool = False) -> pd.DataFrame:
        """Cartas más jugadas en un arquetipo, con % de mazos que las incluyen."""
        return self.q(
            """SELECT dc.card_name, COUNT(DISTINCT dc.deck_id) AS decks,
                      ROUND(COUNT(DISTINCT dc.deck_id) * 100.0 /
                            (SELECT COUNT(*) FROM decks WHERE archetype = ?), 1) AS pct_mazos,
                      ROUND(AVG(dc.quantity), 2) AS copias_prom,
                      MAX(c.price_usd) AS price_usd
               FROM deck_cards dc
               JOIN decks d ON d.id = dc.deck_id
               JOIN cards c ON c.name = dc.card_name
               WHERE d.archetype = ? AND dc.is_sideboard = ?
               GROUP BY dc.card_name
               HAVING pct_mazos >= ?
               ORDER BY decks DESC""",
            [archetype, archetype, int(sideboard), min_pct],
        )

    def close(self):
        self.conn.close()
