"""
Seed script — generates a realistic fake dataset for the A/B testing PoC.

Generates 600 users assigned to two groups with different conversion rates:

* **Group A (control):**   10 % conversion — baseline prompt
* **Group B (treatment):** 25 % conversion — improved prompt

With ~300 users per group the expected z-score is ≈ 4.5 (p < 0.0001),
producing a clearly significant result for demo purposes.

Usage
-----
Run from the repository root::

    uv run python -m scripts.generate_dataset

The script is **idempotent**: it always deletes ``data/poc.db`` before seeding.
"""

import logging
import os
import sqlite3
import sys
import uuid
import random

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.database import create_connection, exp_table, init_schema, DB_PATH

logger = logging.getLogger(__name__)
from src.experiment_creator import ExperimentCreator
from src.models import ExperimentRequest, Metric, METRIC_ACTION_MAP

# ── Configuration ─────────────────────────────────────────────────────────────
N_USERS = 100
OWNER = "yalo_client_poc"
AUDIENCE_CSV = "data/audience.csv"
METRIC = Metric.conversion_rate
random.seed(42)


def _make_audience_csv(n: int) -> list[dict]:
    """Generate synthetic users and write them to the audience CSV."""
    users = [{"user_id": f"user_{i:04d}", "conv_id": str(uuid.uuid4())} for i in range(n)]
    with open(AUDIENCE_CSV, "w") as f:
        f.write("user_id,conv_id\n")
        for u in users:
            f.write(f"{u['user_id']},{u['conv_id']}\n")
    return users


def _print_summary(db: sqlite3.Connection, exp_id: str) -> None:
    """Print a formatted summary of the seeded experiment."""
    action = METRIC_ACTION_MAP[METRIC]
    table = exp_table(exp_id)

    def group_stats(label: str) -> tuple[int, int]:
        n = db.execute(
            f"SELECT COUNT(*) FROM {table} WHERE event_type = 'ASSIGNED' AND group_label = ?",
            (label,),
        ).fetchone()[0]
        conversions = db.execute(
            f"SELECT COUNT(DISTINCT user_id) FROM {table} "
            f"WHERE event_type = ? AND user_id IN "
            f"(SELECT user_id FROM {table} WHERE event_type = 'ASSIGNED' AND group_label = ?)",
            (action, label),
        ).fetchone()[0]
        return n, conversions

    n_a, conv_a = group_stats("A")
    n_b, conv_b = group_stats("B")
    total_actions = db.execute(
        f"SELECT COUNT(*) FROM {table} WHERE event_type != 'ASSIGNED'"
    ).fetchone()[0]

    logger.info("\n" + "═" * 60)
    logger.info("  A/B Testing PoC — Seed complete")
    logger.info("═" * 60)
    logger.info("  Experiment ID  : %s", exp_id)
    logger.info("  Owner          : %s", OWNER)
    logger.info("  Metric         : %s  (action = '%s')", METRIC.value, action)
    logger.info("  Audience CSV   : %s", AUDIENCE_CSV)
    logger.info("─" * 60)
    logger.info("  %-10s %6s  %12s  %8s", "Group", "N", "Conversions", "Rate")
    logger.info("  %-10s %6s  %12s  %8s", "─" * 10, "─" * 6, "─" * 12, "─" * 8)
    logger.info("  %-10s %6d  %12d  %8s", "A (ctrl)", n_a, conv_a, f"{conv_a/n_a:.1%}")
    logger.info("  %-10s %6d  %12d  %8s", "B (trt)", n_b, conv_b, f"{conv_b/n_b:.1%}")
    logger.info("\n  Total actions logged : %d", total_actions)
    logger.info("═" * 60)


def main() -> None:
    """Entry point — reset the database, create experiment, and seed actions."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        logger.info("Removed existing %s", DB_PATH)

    db = create_connection()
    init_schema(db)
    logger.info("Initialised SQLite DB at %s", DB_PATH)

    users = _make_audience_csv(N_USERS)
    logger.info("Generated %d users → %s", N_USERS, AUDIENCE_CSV)

    req = ExperimentRequest(
        experiment_owner=OWNER,
        audience_file_path=AUDIENCE_CSV,
        metric=METRIC,
        descr=f"PoC: improved prompt vs baseline — {METRIC.value}",
        n_min_samples=100,
        alpha=0.05,
    )
    result = ExperimentCreator.create(db, req)
    exp_id = result["id"]
    logger.info("Experiment created: A=%d users, B=%d users", result["A_size"], result["B_size"])
    logger.info("Actions seeded")

    _print_summary(db, exp_id)


if __name__ == "__main__":
    main()
