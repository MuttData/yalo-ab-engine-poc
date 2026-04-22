"""FastAPI application — entry point for the A/B testing service."""

import os
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from src.database import create_connection, exp_table, get_db, init_schema
from src.experiment_creator import ExperimentCreator
from src.experiment_executor import ExperimentExecutor
from src.models import ActionRequest, ExperimentMetadata, ExperimentRequest
from src.responses import (
    EXPERIMENT_CREATED,
    EXPERIMENT_EXECUTED_SUCCESSFULLY,
    EXPERIMENT_EXECUTION_FAILED,
    EXPERIMENT_FAILED,
)

_STATIC = Path(__file__).parent.parent / "static"
_UPLOAD_DIR = Path(__file__).parent.parent / "data"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize schema on startup; nothing to clean up (per-request connections)."""
    conn = create_connection()
    init_schema(conn)
    conn.close()
    yield


app = FastAPI(
    title="Yalo A/B Testing API",
    description="Register experiments, split audiences, and run statistical tests.",
    version="0.1.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard() -> str:
    """Serve the single-page A/B testing dashboard."""
    return (_STATIC / "index.html").read_text()


@app.post("/upload-audience")
def upload_audience(file: UploadFile = File(...)) -> dict:
    """
    Save an uploaded audience CSV to the ``data/`` directory.

    Returns
    -------
    dict
        ``{"path": "<server-side path>"}`` — pass this as ``audience_file_path``
        when calling ``/new-experiment``.
    """
    _UPLOAD_DIR.mkdir(exist_ok=True)
    safe_name = os.path.basename(file.filename or "audience.csv")
    dest = _UPLOAD_DIR / safe_name
    with dest.open("wb") as buf:
        shutil.copyfileobj(file.file, buf)
    return {"path": str(dest)}


@app.post("/new-experiment")
def create_new_experiment(
    experiment_request: ExperimentRequest,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Register a new A/B experiment."""
    try:
        experiment = ExperimentCreator.create(db, experiment_request)
    except Exception as e:
        return EXPERIMENT_FAILED(err=e)
    return EXPERIMENT_CREATED(experiment)


@app.post("/action")
def log_action(
    action_request: ActionRequest,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Log a user action for an experiment.

    Looks up the user's group assignment from the per-experiment table
    then appends the action event.
    """
    table = exp_table(action_request.exp_id)
    assignment = db.execute(
        f"SELECT group_label FROM {table} WHERE user_id = ? AND event_type = 'ASSIGNED'",
        (action_request.user_id,),
    ).fetchone()
    if assignment is None:
        return {
            "action": None,
            "error": f"User '{action_request.user_id}' not assigned to experiment '{action_request.exp_id}'",
        }

    event_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    db.execute(
        f"INSERT INTO {table} "
        "(event_id, user_id, conv_id, group_label, param, event_type, payload, created_at) "
        "VALUES (?, ?, ?, NULL, NULL, ?, ?, ?)",
        (event_id, action_request.user_id, action_request.conv_id,
         action_request.event_type, action_request.payload, now),
    )
    db.commit()
    return {"action": {"event_id": event_id, "event_type": action_request.event_type}, "error": None}


@app.post("/execute-experiment")
def execute_experiment(
    experiment_metadata: ExperimentMetadata,
    db: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Run the statistical test pipeline for an existing experiment.

    Computes a two-proportion z-test and Bayesian P(B > A), persists the
    result snapshot, and marks the experiment DONE if significant.
    """
    try:
        results = ExperimentExecutor.execute(db, experiment_metadata)
    except Exception as e:
        return EXPERIMENT_EXECUTION_FAILED(err=e)
    return EXPERIMENT_EXECUTED_SUCCESSFULLY(results)


@app.get("/experiments")
def list_experiments(db: sqlite3.Connection = Depends(get_db)) -> dict:
    """List all experiments with group sizes and their latest result snapshot."""
    exps = db.execute(
        "SELECT exp_id, client_id, descr, metric, status, n_min_samples, alpha, "
        "param_a, param_b, created_at FROM experiments ORDER BY created_at DESC"
    ).fetchall()

    if not exps:
        return {"experiments": []}

    exp_ids = [e["exp_id"] for e in exps]
    placeholders = ",".join("?" * len(exp_ids))

    latest_rows = db.execute(
        f"""SELECT er.* FROM experiment_results er
            INNER JOIN (
                SELECT exp_id, MAX(executed_at) AS max_at
                FROM experiment_results
                WHERE exp_id IN ({placeholders})
                GROUP BY exp_id
            ) sub ON er.exp_id = sub.exp_id AND er.executed_at = sub.max_at""",
        exp_ids,
    ).fetchall()
    latest_by_exp = {r["exp_id"]: dict(r) for r in latest_rows}

    result = []
    for exp in exps:
        exp_dict = dict(exp)
        table = exp_table(exp["exp_id"])
        counts_rows = db.execute(
            f"SELECT group_label, COUNT(*) as n FROM {table} "
            "WHERE event_type = 'ASSIGNED' GROUP BY group_label"
        ).fetchall()
        exp_dict["group_counts"] = {r["group_label"]: r["n"] for r in counts_rows}
        exp_dict["group_params"] = {"A": exp["param_a"], "B": exp["param_b"]}
        exp_dict["audience_size"] = sum(r["n"] for r in counts_rows)
        exp_dict["latest_result"] = latest_by_exp.get(exp["exp_id"])
        result.append(exp_dict)

    return {"experiments": result}


@app.get("/results/{exp_id}")
def get_results(exp_id: str, db: sqlite3.Connection = Depends(get_db)) -> dict:
    """Return all result snapshots for one experiment, newest first."""
    rows = db.execute(
        """SELECT run_id, n_a, n_b, stat_a, stat_b, z_score, p_value, prob_b_gt_a,
                  method, is_significant, executed_at
           FROM experiment_results WHERE exp_id = ? ORDER BY executed_at DESC""",
        (exp_id,),
    ).fetchall()
    return {"exp_id": exp_id, "runs": [dict(r) for r in rows]}
