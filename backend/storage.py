"""SQLite persistence for SessionState (24h TTL) and OpenStreetMap MCP cache."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.models import SessionState

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "app_state.db"
SESSION_TTL_SECONDS = 24 * 3600
# Metro stations and shops change slowly, and the public Overpass API is slow; keep a week.
OSM_CACHE_TTL_SECONDS = int(os.getenv("OSM_CACHE_TTL_SECONDS", str(7 * 24 * 3600)))


class SQLiteStorage:
    """Lightweight SQLite store for sessions and cached OSM MCP responses."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        default_path = Path("/tmp/app_state.db") if os.getenv("VERCEL") else DEFAULT_DB_PATH
        resolved = Path(db_path or os.getenv("SQLITE_DB_PATH", str(default_path)))
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = resolved
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS osm_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    confirmation_code TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    listing_id TEXT NOT NULL,
                    society_name TEXT NOT NULL,
                    neighborhood TEXT NOT NULL,
                    slot_iso TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS owner_listings (
                    listing_id TEXT PRIMARY KEY,
                    listing_json TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def save_session(self, state: SessionState) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, state_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (state.session_id, state.model_dump_json(), now),
            )
            conn.commit()

    def load_session(self, session_id: str) -> SessionState | None:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json, updated_at FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if not row:
                return None
            if now - float(row["updated_at"]) > SESSION_TTL_SECONDS:
                conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
                conn.commit()
                return None
            return SessionState.model_validate_json(row["state_json"])

    def get_osm_cache(self, cache_key: str) -> dict[str, Any] | None:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json, created_at FROM osm_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            if now - float(row["created_at"]) > OSM_CACHE_TTL_SECONDS:
                conn.execute("DELETE FROM osm_cache WHERE cache_key = ?", (cache_key,))
                conn.commit()
                return None
            return json.loads(row["payload_json"])

    def set_osm_cache(self, cache_key: str, payload: dict[str, Any]) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO osm_cache (cache_key, payload_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                (cache_key, json.dumps(payload), now),
            )
            conn.commit()

    def save_booking(
        self,
        confirmation_code: str,
        session_id: str,
        listing_id: str,
        society_name: str,
        neighborhood: str,
        slot_iso: str,
        status: str = "pending",
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bookings (confirmation_code, session_id, listing_id, society_name, neighborhood, slot_iso, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(confirmation_code) DO UPDATE SET
                    slot_iso = excluded.slot_iso,
                    status = excluded.status
                """,
                (confirmation_code, session_id, listing_id, society_name, neighborhood, slot_iso, status, now),
            )
            conn.commit()

    def list_bookings(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT confirmation_code, session_id, listing_id, society_name, neighborhood, slot_iso, status, created_at "
                "FROM bookings ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def update_booking_status(self, confirmation_code: str, status: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE bookings SET status = ? WHERE confirmation_code = ?",
                (status, confirmation_code),
            )
            conn.commit()
            row = conn.execute(
                "SELECT confirmation_code, session_id, listing_id, society_name, neighborhood, slot_iso, status, created_at "
                "FROM bookings WHERE confirmation_code = ?",
                (confirmation_code,),
            ).fetchone()
            return dict(row) if row else None

    def save_owner_listing(self, listing_id: str, listing_dict: dict[str, Any], is_active: bool = True) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO owner_listings (listing_id, listing_json, is_active, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(listing_id) DO UPDATE SET
                    listing_json = excluded.listing_json,
                    is_active = excluded.is_active,
                    updated_at = excluded.updated_at
                """,
                (listing_id, json.dumps(listing_dict), 1 if is_active else 0, now),
            )
            conn.commit()

    def list_owner_listings(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT listing_id, listing_json, is_active FROM owner_listings ORDER BY updated_at DESC"
            ).fetchall()
            return [
                {**json.loads(r["listing_json"]), "_is_active": bool(r["is_active"])}
                for r in rows
            ]
