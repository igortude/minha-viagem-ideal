"""Persistência local em SQLite: histórico de buscas e alertas de preço."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "minha-viagem-ideal.db"
_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    origin_id TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    origin_label TEXT,
    destination_label TEXT,
    depart TEXT NOT NULL,
    ret TEXT,
    adults INTEGER NOT NULL DEFAULT 1,
    children INTEGER NOT NULL DEFAULT 0,
    infants INTEGER NOT NULL DEFAULT 0,
    modes TEXT,
    cabin TEXT,
    params TEXT
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id INTEGER NOT NULL,
    mode TEXT,
    provider TEXT,
    carrier TEXT,
    is_estimate INTEGER,
    depart_at TEXT,
    arrive_at TEXT,
    duration_min INTEGER,
    stops INTEGER,
    price_adult REAL,
    total_family REAL,
    currency TEXT,
    booking_url TEXT,
    FOREIGN KEY (search_id) REFERENCES searches(id)
);

CREATE TABLE IF NOT EXISTS watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    label TEXT,
    origin_id TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    depart TEXT NOT NULL,
    ret TEXT,
    adults INTEGER NOT NULL DEFAULT 1,
    children INTEGER NOT NULL DEFAULT 0,
    infants INTEGER NOT NULL DEFAULT 0,
    modes TEXT,
    cabin TEXT,
    target REAL,
    last_price REAL,
    last_mode TEXT,
    last_checked TEXT,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_searches_route ON searches(origin_id, destination_id, created_at);
CREATE INDEX IF NOT EXISTS idx_offers_search ON offers(search_id);

CREATE TABLE IF NOT EXISTS cache (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS itineraries (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    city_id TEXT,
    payload TEXT NOT NULL
);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _LOCK, _connect() as conn:
        conn.executescript(SCHEMA)


def save_search(query: dict, offers: list[dict]) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, _connect() as conn:
        cur = conn.execute(
            """INSERT INTO searches
               (created_at, origin_id, destination_id, origin_label, destination_label,
                depart, ret, adults, children, infants, modes, cabin, params)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                now,
                query["origin"],
                query["destination"],
                query.get("origin_label"),
                query.get("destination_label"),
                query["depart"],
                query.get("ret"),
                query["adults"],
                query["children"],
                query["infants"],
                ",".join(query.get("modes", [])),
                query.get("cabin", "ECONOMY"),
                json.dumps(query, ensure_ascii=False),
            ),
        )
        search_id = cur.lastrowid
        rows = [
            (
                search_id,
                o["mode"],
                o["provider"],
                o["out"]["carrier"],
                int(o["is_estimate"]),
                o["out"]["depart_at"],
                o["out"]["arrive_at"],
                o["out"]["duration_min"],
                o["out"]["stops"],
                o["price_adult"],
                o["total_family"],
                o["currency"],
                o["booking_url"],
            )
            for o in offers
        ]
        conn.executemany(
            """INSERT INTO offers
               (search_id, mode, provider, carrier, is_estimate, depart_at, arrive_at,
                duration_min, stops, price_adult, total_family, currency, booking_url)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    return search_id


def history(origin_id: str, destination_id: str, limit: int = 20) -> list[dict]:
    """Menor preço total por busca, para desenhar a tendência."""
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            """SELECT s.created_at, s.depart, s.ret, s.modes, MIN(o.total_family) AS cheapest,
                      o.mode, o.currency
               FROM searches s
               JOIN offers o ON o.search_id = s.id
               WHERE s.origin_id = ? AND s.destination_id = ?
               GROUP BY s.id
               ORDER BY s.id DESC
               LIMIT ?""",
            (origin_id, destination_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_watch(payload: dict) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, _connect() as conn:
        cur = conn.execute(
            """INSERT INTO watches
               (created_at, label, origin_id, destination_id, depart, ret, adults, children,
                infants, modes, cabin, target, last_price, last_mode, last_checked, active)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            (
                now,
                payload.get("label"),
                payload["origin"],
                payload["destination"],
                payload["depart"],
                payload.get("ret"),
                payload.get("adults", 1),
                payload.get("children", 0),
                payload.get("infants", 0),
                ",".join(payload.get("modes", ["air"])),
                payload.get("cabin", "ECONOMY"),
                payload.get("target"),
                payload.get("last_price"),
                payload.get("last_mode"),
                now,
            ),
        )
        watch_id = cur.lastrowid
        row = conn.execute("SELECT * FROM watches WHERE id = ?", (watch_id,)).fetchone()
    return dict(row)


def list_watches() -> list[dict]:
    with _LOCK, _connect() as conn:
        rows = conn.execute("SELECT * FROM watches WHERE active = 1 ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def update_watch(watch_id: int, last_price: float | None, last_mode: str | None) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, _connect() as conn:
        conn.execute(
            "UPDATE watches SET last_price = COALESCE(?, last_price), last_mode = COALESCE(?, last_mode), last_checked = ? WHERE id = ?",
            (last_price, last_mode, now, watch_id),
        )


def delete_watch(watch_id: int) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM watches WHERE id = ?", (watch_id,))
    return cur.rowcount > 0


def stats() -> dict:
    with _LOCK, _connect() as conn:
        searches = conn.execute("SELECT COUNT(*) FROM searches").fetchone()[0]
        watches = conn.execute("SELECT COUNT(*) FROM watches WHERE active = 1").fetchone()[0]
    return {"searches": searches, "watches": watches, "db": str(DB_PATH)}


# --------------------------------------------------------------------------
# cache de dados externos (OpenStreetMap) e roteiros gerados
# --------------------------------------------------------------------------
def cache_get(kind: str, key: str, max_age_seconds: int) -> dict | None:
    with _LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT payload, created_at FROM cache WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
    if not row:
        return None
    try:
        created = datetime.fromisoformat(row["created_at"])
    except ValueError:
        return None
    if (datetime.now() - created).total_seconds() > max_age_seconds:
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


def cache_put(kind: str, key: str, payload: dict) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO cache (kind, key, payload, created_at) VALUES (?,?,?,?)",
            (kind, key, json.dumps(payload, ensure_ascii=False), now),
        )


def save_itinerary(itin: dict) -> str:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO itineraries (id, created_at, city_id, payload) VALUES (?,?,?,?)",
            (itin["id"], now, itin.get("city", {}).get("id"), json.dumps(itin, ensure_ascii=False)),
        )
    return itin["id"]


def get_itinerary(itin_id: str) -> dict | None:
    with _LOCK, _connect() as conn:
        row = conn.execute("SELECT payload FROM itineraries WHERE id = ?", (itin_id,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["payload"])
    except json.JSONDecodeError:
        return None


def list_itineraries(limit: int = 20) -> list[dict]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT id, created_at, city_id, payload FROM itineraries ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for row in rows:
        try:
            data = json.loads(row["payload"])
        except json.JSONDecodeError:
            continue
        out.append(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "city": data.get("city", {}),
                "arrive": data.get("arrive"),
                "leave": data.get("leave"),
                "days": len(data.get("days", [])),
            }
        )
    return out
