"""Pydantic request/response models and shared enumerations."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Metric(StrEnum):
    """Supported optimisation metrics for A/B experiments."""

    conversion_rate = "conversion_rate"
    click_rate = "click_rate"


class EventType(StrEnum):
    """Event types stored in per-experiment event-log tables."""

    ASSIGNED = "ASSIGNED"
    BUY = "BUY"
    CLICK = "CLICK"
    IGNORE = "IGNORE"


METRIC_ACTION_MAP: dict[Metric, EventType] = {
    Metric.conversion_rate: EventType.BUY,
    Metric.click_rate: EventType.CLICK,
}


class ExperimentRequest(BaseModel):
    """Payload for ``POST /new-experiment``."""

    experiment_owner: str = Field(..., description="Client/owner ID")
    audience_file_path: str = Field(..., description="Server-side path to audience CSV")
    metric: Metric = Field(..., description="Metric to optimise")
    descr: str = Field(default="", description="Human-readable description")
    n_min_samples: int = Field(default=100, description="Minimum samples per group")
    alpha: float = Field(default=0.05, description="Significance level")
    param_a: str | None = Field(default=None, description="Parameter sent to group A users")
    param_b: str | None = Field(default=None, description="Parameter sent to group B users")


class ExperimentMetadata(BaseModel):
    """Payload for ``POST /execute-experiment``."""

    id: str = Field(..., description="Experiment UUID")
    owner: str = Field(..., description="Client/owner ID")
    metric: Metric = Field(..., description="Metric being tested")


class ActionRequest(BaseModel):
    """Payload for ``POST /action``."""

    exp_id: str = Field(..., description="Experiment UUID")
    user_id: str = Field(..., description="User identifier")
    conv_id: str = Field(..., description="Conversation identifier")
    event_type: EventType = Field(..., description="Action performed by the user")
    payload: str | None = Field(default=None, description="Optional action payload")
