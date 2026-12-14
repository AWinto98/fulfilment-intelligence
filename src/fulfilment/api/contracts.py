"""Public operational fields only. Dates use timezone-naive dataset wall time."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, model_validator

Strategy = Literal["deadline", "milestone"]
Capacity = Annotated[int, Field(ge=1, le=500)]
ID_PATTERN = r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$"
Identifier = Annotated[str, Field(pattern=ID_PATTERN)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class Page(Contract):
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int = Field(default=50, ge=1, le=100)


class Scope(Contract):
    run_id: Identifier
    cutoff: NaiveDatetime


class Selection(Scope):
    strategy: Strategy = "deadline"
    capacity: Capacity = 100


class Run(Contract):
    run_id: Identifier
    source: str
    feature_hash: str
    capacity: Capacity
    reentry: Literal["daily"]


class Morning(Scope):
    eligible: int = Field(ge=0)


class Summary(Selection):
    eligible: int
    selected: int
    baseline_capacity: Capacity
    scenario: bool


class Order(Scope):
    order_id: str
    strategy: Strategy
    rank: int = Field(ge=1)
    score: int
    score_unit: Literal["points", "none"]
    deadline: NaiveDatetime
    age_hours: float = Field(ge=0)
    remaining_hours: float = Field(gt=0)
    approved_at: NaiveDatetime | None
    handoff_at: NaiveDatetime | None
    milestone: str
    ambiguous: bool
    seller_count: int
    seller_id: str | None
    missing: dict[str, str]
    action: str
    reason: str

    @model_validator(mode="after")
    def visible(self):
        if self.deadline <= self.cutoff or any(
            event and event > self.cutoff for event in (self.approved_at, self.handoff_at)
        ):
            raise ValueError("Snapshot time inconsistency")
        return self


class Queue(Summary, Page):
    orders: list[Order]


class Seller(Scope):
    seller_id: str
    observed_deliveries: int = Field(ge=0)
    late_share: float | None = Field(ge=0, le=1)
    market_share_late: float = Field(ge=0, le=1)
    rate_unit: Literal["fraction"] = "fraction"
    minimum_sample: int = 20
    missing_reason: str | None
    representative_orders: int


class Comparison(Scope):
    eligible: int
    baseline_capacity: int
    capacity: Capacity
    selected_per_strategy: int
    shared_orders: int
    deadline_only: int
    milestone_only: int
    scenario: bool
    measurement: Literal["queue_membership"] = "queue_membership"


class Factor(Contract):
    feature: str
    value: dict[str, float]
    direction: Literal["increases", "decreases", "neutral"]
    contribution: float
    unit: Literal["log_odds"]
    evidence_ref: str
    description: str


class ModelVersion(Contract):
    run_id: str
    source: str
    feature_hash: str
    schema_digest: str = Field(alias="schema")
    model_sha256: str
    format: str


class Explanation(Contract):
    status: Literal["available"]
    version: ModelVersion
    cutoff: NaiveDatetime
    order_id: str
    deadline: NaiveDatetime
    score: float = Field(ge=0, le=1)
    base_value: float
    margin: float
    unit: Literal["log_odds"]
    calibrated: Literal[False]
    factors: list[Factor]
    increasing: Factor | None
    decreasing: Factor | None
    remainder: float


class Unavailable(Contract):
    status: Literal["unavailable"] = "unavailable"
    factors: list[Factor] = Field(default_factory=list, max_length=0)
    text: str


class Error(Contract):
    code: str
    message: str
    request_id: str
