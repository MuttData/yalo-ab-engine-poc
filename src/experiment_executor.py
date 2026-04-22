"""Runs the statistical analysis for a registered experiment."""

import uuid
import sqlite3
from datetime import datetime, timezone

import polars as pl

from src.database import exp_table
from src.models import ExperimentMetadata, Metric, METRIC_ACTION_MAP
from src.stats import two_proportion_z_test, bayesian_beta_test


class ExperimentExecutor:
    """
    Executes the statistical test pipeline for a given experiment.

    The pipeline is:
    1. Validate the experiment exists and load alpha.
    2. Load group assignments from the per-experiment SQLite table.
    3. Fetch action events from the per-experiment SQLite table.
    4. Compute frequentist (z-test) and Bayesian (Beta) statistics.
    5. Persist the result snapshot and, if significant, mark the experiment DONE.
    """

    @staticmethod
    def execute(db: sqlite3.Connection, experiment_metadata: ExperimentMetadata) -> dict:
        exp_id = experiment_metadata.id
        owner = experiment_metadata.owner
        metric = experiment_metadata.metric

        alpha = ExperimentExecutor._load_alpha(db, exp_id, owner)
        A, B = ExperimentExecutor._get_audience(db, exp_id)
        A_actions, B_actions = ExperimentExecutor._get_actions(db, exp_id, A, B)

        A_stats, B_stats, result = ExperimentExecutor._compute_stats(
            A, B, A_actions, B_actions, metric, alpha
        )
        ExperimentExecutor._persist_result(db, exp_id, A_stats, B_stats, result)

        if result["is_significant"]:
            ExperimentExecutor._mark_done(db, exp_id)

        db.commit()

        return {
            "experiment_id": exp_id,
            "owner": owner,
            "A_stats": A_stats,
            "B_stats": B_stats,
            **result,
        }

    @staticmethod
    def _load_alpha(db: sqlite3.Connection, exp_id: str, owner: str) -> float:
        row = db.execute(
            "SELECT alpha FROM experiments WHERE exp_id = ? AND client_id = ?", (exp_id, owner)
        ).fetchone()
        if row is None:
            raise ValueError(f"Experiment '{exp_id}' not found for owner '{owner}'")
        return row["alpha"]

    @staticmethod
    def _get_audience(
        db: sqlite3.Connection,
        exp_id: str,
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        empty = pl.DataFrame(schema={"user_id": pl.String, "conv_id": pl.String})
        table = exp_table(exp_id)
        rows = db.execute(
            f"SELECT user_id, conv_id, group_label FROM {table} WHERE event_type = 'ASSIGNED'"
        ).fetchall()
        groups: dict[str, list] = {"A": [], "B": []}
        for r in rows:
            groups[r["group_label"]].append(r)

        def to_df(rs: list) -> pl.DataFrame:
            if not rs:
                return empty
            return pl.DataFrame({"user_id": [r["user_id"] for r in rs], "conv_id": [r["conv_id"] for r in rs]})

        return to_df(groups["A"]), to_df(groups["B"])

    @staticmethod
    def _get_actions(
        db: sqlite3.Connection,
        exp_id: str,
        A: pl.DataFrame,
        B: pl.DataFrame,
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        empty = pl.DataFrame(schema={"conv_id": pl.String, "user_id": pl.String, "action_type": pl.String})
        table = exp_table(exp_id)
        rows = db.execute(
            f"SELECT conv_id, user_id, event_type FROM {table} WHERE event_type != 'ASSIGNED'"
        ).fetchall()

        if not rows:
            return empty, empty

        actions_df = pl.DataFrame({
            "conv_id": [r["conv_id"] for r in rows],
            "user_id": [r["user_id"] for r in rows],
            "action_type": [r["event_type"] for r in rows],
        })
        a_ids = set(A["conv_id"].to_list())
        return (
            actions_df.filter(pl.col("conv_id").is_in(a_ids)),
            actions_df.filter(~pl.col("conv_id").is_in(a_ids)),
        )

    @staticmethod
    def _compute_stats(
        A: pl.DataFrame,
        B: pl.DataFrame,
        A_actions: pl.DataFrame,
        B_actions: pl.DataFrame,
        metric: Metric,
        alpha: float,
    ) -> tuple[dict, dict, dict]:
        action_type = METRIC_ACTION_MAP[metric]
        n_a, n_b = len(A), len(B)

        def count_conversions(actions: pl.DataFrame) -> int:
            if actions.is_empty():
                return 0
            return actions.filter(pl.col("action_type") == action_type)["user_id"].n_unique()

        conv_a = count_conversions(A_actions)
        conv_b = count_conversions(B_actions)

        rate_a, rate_b, z, p_value, is_sig = two_proportion_z_test(n_a, conv_a, n_b, conv_b, alpha)
        prob_b_gt_a = bayesian_beta_test(n_a, conv_a, n_b, conv_b)

        A_stats = {"n": n_a, "conversions": conv_a, "rate": round(rate_a, 4)}
        B_stats = {"n": n_b, "conversions": conv_b, "rate": round(rate_b, 4)}
        result = {
            "z_score": z,
            "p_value": p_value,
            "prob_b_gt_a": prob_b_gt_a,
            "is_significant": is_sig,
            "alpha": alpha,
            "method": "FREQ+BAYES",
        }
        return A_stats, B_stats, result

    @staticmethod
    def _persist_result(
        db: sqlite3.Connection,
        exp_id: str,
        A_stats: dict,
        B_stats: dict,
        result: dict,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            """INSERT INTO experiment_results
               (run_id, exp_id, n_a, n_b, stat_a, stat_b, z_score, p_value,
                prob_b_gt_a, method, is_significant, executed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(uuid.uuid4()), exp_id,
                A_stats["n"], B_stats["n"],
                A_stats["rate"], B_stats["rate"],
                result["z_score"], result["p_value"], result["prob_b_gt_a"],
                result["method"], int(result["is_significant"]), now,
            ),
        )

    @staticmethod
    def _mark_done(db: sqlite3.Connection, exp_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            "UPDATE experiments SET status = 'DONE', updated_at = ? WHERE exp_id = ?",
            (now, exp_id),
        )
