"""SQLite persistence layer for the A/B testing PoC."""

import os
import sqlite3
from collections.abc import Generator
from pathlib import Path

DB_PATH = str(Path(__file__).parent.parent / "data" / "poc.db")


def exp_table(exp_id: str) -> str:
    """Return the quoted SQLite table name for a per-experiment event log."""
    return f'"experiment_{exp_id}"'


def create_connection() -> sqlite3.Connection:
    """Open a SQLite connection with Row factory enabled."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db_exists = os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    if not db_exists:
        os.chmod(DB_PATH, 0o664)
    conn.row_factory = sqlite3.Row
    return conn


def get_db() -> Generator[sqlite3.Connection, None, None]:
    """FastAPI dependency that yields a per-request connection."""
    conn = create_connection()
    try:
        yield conn
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    """Create all required tables if they do not exist."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS experiments (
            exp_id          TEXT PRIMARY KEY,
            client_id       TEXT NOT NULL,
            descr           TEXT,
            split_hash_seed INTEGER NOT NULL,
            metric          TEXT    NOT NULL,
            n_min_samples   INTEGER DEFAULT 100,
            alpha           REAL    DEFAULT 0.05,
            param_a         TEXT,
            param_b         TEXT,
            status          TEXT    DEFAULT 'ACTIVE',
            created_at      TEXT    NOT NULL,
            updated_at      TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS experiment_results (
            run_id         TEXT PRIMARY KEY,
            exp_id         TEXT NOT NULL,
            n_a            INTEGER NOT NULL,
            n_b            INTEGER NOT NULL,
            stat_a         REAL    NOT NULL,
            stat_b         REAL    NOT NULL,
            z_score        REAL,
            p_value        REAL,
            prob_b_gt_a    REAL,
            method         TEXT    DEFAULT 'FREQ+BAYES',
            is_significant INTEGER NOT NULL,
            executed_at    TEXT    NOT NULL
        );
    """)
    conn.commit()


def create_experiment_table(conn: sqlite3.Connection, exp_id: str) -> None:
    """Create the per-experiment event-log table."""
    table = exp_table(exp_id)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {table} (
            event_id    TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            conv_id     TEXT NOT NULL,
            group_label TEXT,
            param       TEXT,
            event_type  TEXT NOT NULL,
            payload     TEXT,
            created_at  TEXT NOT NULL
        )
    """)
    conn.commit()
