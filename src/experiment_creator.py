"""Registers new A/B experiments and persists audience assignments."""

import logging
import uuid
import random
import sqlite3
from datetime import datetime, timedelta, timezone

import polars as pl

logger = logging.getLogger(__name__)

from src.database import create_experiment_table, exp_table
from src.models import EventType, ExperimentRequest, Metric, METRIC_ACTION_MAP


class ExperimentCreator:
    """
    Creates experiments by splitting an audience into two groups (A / B)
    using a deterministic hash and persisting the assignments to SQLite.
    """

    MAX_INT_RND_SALT = 5000
    # Simulated conversion rates used when seeding random actions (PoC only)
    _RATE_A = 0.10
    _RATE_B = 0.25
    _CLICK_RATE = 0.60

    @staticmethod
    def create(db: sqlite3.Connection, experiment_request: ExperimentRequest) -> dict:
        exp_id = str(uuid.uuid4())
        owner = experiment_request.experiment_owner
        metric = experiment_request.metric
        param_a = experiment_request.param_a
        param_b = experiment_request.param_b

        audience = ExperimentCreator._read_audience(experiment_request.audience_file_path)
        salt = random.randint(0, ExperimentCreator.MAX_INT_RND_SALT)
        A, B = ExperimentCreator._split_audience(audience, salt)
        ExperimentCreator._persist(db, exp_id, owner, metric, salt, experiment_request, A, B)

        ExperimentCreator._send_messages(A, B, param_a, param_b, db, exp_id, metric)

        return {
            "id": exp_id,
            "owner": owner,
            "metric": metric,
            "audience_size": len(audience),
            "A_size": len(A),
            "B_size": len(B),
        }

    @staticmethod
    def _send_messages(
        A: pl.DataFrame, 
        B: pl.DataFrame, 
        param_a: str | None, 
        param_b: str | None,
        db: sqlite3.Connection,
        exp_id: str,
        metric: Metric,
    ) -> None:
        """Simulate sending experiment messages to users (PoC substitute for real message delivery)."""
        for group_df, param in ((A, param_a), (B, param_b)):
            for uid, cid in zip(group_df["user_id"].to_list(), group_df["conv_id"].to_list()):
                logger.debug("Sending message with param '%s' to user '%s' in conv '%s'", param, uid, cid)

        ExperimentCreator._seed_actions(db, exp_id, metric, A, B)

    @staticmethod
    def _read_audience(path: str) -> pl.DataFrame:
        return pl.read_csv(path)

    @staticmethod
    def _split_audience(
        audience: pl.DataFrame,
        salt: int,
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        audience = audience.with_columns(
            (pl.col("user_id").hash(seed=salt) % 2).alias("group")
        )
        A = audience.filter(pl.col("group") == 0).drop("group")
        B = audience.filter(pl.col("group") == 1).drop("group")
        return A, B

    @staticmethod
    def _seed_actions(
        db: sqlite3.Connection,
        exp_id: str,
        metric: Metric,
        A: pl.DataFrame,
        B: pl.DataFrame,
    ) -> None:
        """Simulate user responses for both groups (PoC substitute for real message delivery)."""
        table = exp_table(exp_id)
        primary = METRIC_ACTION_MAP[metric]
        secondary = next(v for k, v in METRIC_ACTION_MAP.items() if k != metric)
        now = datetime.now(timezone.utc)

        rows = []
        for group_df, rate in ((A, ExperimentCreator._RATE_A), (B, ExperimentCreator._RATE_B)):
            for uid, cid in zip(group_df["user_id"].to_list(), group_df["conv_id"].to_list()):
                ts = (now - timedelta(minutes=random.randint(0, 10_000))).isoformat()
                event_type = primary if random.random() < rate else EventType.IGNORE
                rows.append((str(uuid.uuid4()), str(uid), str(cid), None, None, event_type, None, ts))

                if random.random() < ExperimentCreator._CLICK_RATE:
                    ts2 = (now - timedelta(minutes=random.randint(0, 10_000))).isoformat()
                    rows.append((str(uuid.uuid4()), str(uid), str(cid), None, None, secondary, None, ts2))

        db.executemany(
            f"INSERT INTO {table} "
            "(event_id, user_id, conv_id, group_label, param, event_type, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        db.commit()

    @staticmethod
    def _persist(
        db: sqlite3.Connection,
        exp_id: str,
        client_id: str,
        metric: str,
        salt: int,
        req: ExperimentRequest,
        A: pl.DataFrame,
        B: pl.DataFrame,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        create_experiment_table(db, exp_id)
        cur = db.cursor()
        cur.execute(
            """INSERT INTO experiments
               (exp_id, client_id, descr, split_hash_seed, metric, n_min_samples, alpha,
                param_a, param_b, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (exp_id, client_id, req.descr, salt, metric, req.n_min_samples, req.alpha,
             req.param_a, req.param_b, now, now),
        )
        ExperimentCreator._insert_assignments(cur, exp_id, A, "A", req.param_a, now)
        ExperimentCreator._insert_assignments(cur, exp_id, B, "B", req.param_b, now)
        db.commit()

    @staticmethod
    def _insert_assignments(
        cur: sqlite3.Cursor,
        exp_id: str,
        group_df: pl.DataFrame,
        label: str,
        param: str | None,
        now: str,
    ) -> None:
        table = exp_table(exp_id)
        rows = list(zip(group_df["user_id"].to_list(), group_df["conv_id"].to_list()))
        cur.executemany(
            f"INSERT OR IGNORE INTO {table} "
            "(event_id, user_id, conv_id, group_label, param, event_type, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'ASSIGNED', NULL, ?)",
            [(str(uuid.uuid4()), str(uid), str(cid), label, param, now) for uid, cid in rows],
        )
