"""Public API response contracts through Phase 4."""
from typing import Literal
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict, AliasChoices
from app.risk import RiskPolicy


class StoreHealth(BaseModel):
    store: Literal["order", "inventory", "payment", "control"]
    database: str
    expected_revision: str
    revision: str | None
    reachable: bool
    status: Literal["unavailable", "validation_failed", "migration_required", "ready"]
    missing_tables: list[str] | None
    latency_ms: float = Field(ge=0)


class Readiness(BaseModel):
    status: Literal["ready", "degraded"]
    ready: bool
    ready_count: int = Field(ge=0, le=4)
    total_stores: Literal[4]
    stores: list[StoreHealth]


class CatalogItem(BaseModel):
    sku: str
    name: str
    price_minor: int = Field(ge=0)
    currency: Literal["INR"]
    available: int | None = Field(default=None, ge=0)


class Catalog(BaseModel):
    items: list[CatalogItem]


SagaState = Literal["RECEIVED", "RUNNING", "FAILED", "RECONCILING", "PLANNING",
                    "RECOVERING", "VERIFYING", "WAITING", "MANUAL_REQUIRED",
                    "COMPLETED", "COMPENSATED"]


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    sku: str = Field(min_length=1, max_length=80, pattern=r"^[A-Z0-9_-]+$")
    quantity: int = Field(strict=True, gt=0, le=1000)
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


class CheckoutAccepted(BaseModel):
    saga_id: UUID
    order_id: UUID
    state: SagaState
    duplicate: bool


class StepDetail(BaseModel):
    step_name: str
    command_id: UUID
    state: str
    attempt_count: int
    last_error: str | None
    updated_at: datetime


class SagaDetail(BaseModel):
    saga_id: UUID
    order_id: UUID
    correlation_id: UUID
    state: SagaState
    version: int
    created_at: datetime
    updated_at: datetime
    deadline: datetime
    sku: str
    quantity: int
    amount_minor: int
    current_step: str | None
    steps: list[StepDetail]
    verification: dict | None
    incident_id: UUID | None


class TimelineEvent(BaseModel):
    event_id: UUID
    service: str
    operation: str
    observed_at: datetime
    latency_ms: int | None
    outcome: str
    error_code: str | None
    payload: dict


class AttemptDetail(BaseModel):
    attempt_id: UUID
    step_name: str
    command_id: UUID
    started_at: datetime
    finished_at: datetime | None
    outcome: str | None
    latency_ms: int | None
    evidence: dict


class TimelineResponse(BaseModel):
    saga_id: UUID
    events: list[TimelineEvent]
    attempts: list[AttemptDetail]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    detail: ErrorDetail


class FaultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    scenario: Literal["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]
    count: int = Field(default=1, strict=True, ge=1, le=3)
    ttl_s: int = Field(default=120, strict=True, ge=1, le=120)


class FaultArmed(BaseModel):
    fault_id: UUID
    idempotency_key: str
    scenario: str
    step_name: str
    mode: str
    remaining: int
    expires_at: datetime


class IncidentDetail(BaseModel):
    incident_id: UUID
    saga_id: UUID
    error_type: str
    status: Literal["OPEN", "WAITING", "MANUAL_REQUIRED", "RESOLVED"]
    failed_step: str
    detected_at: datetime
    resolved_at: datetime | None
    risk_score: float | None
    risk_factors: dict
    risk_tier: Literal["LOW", "MEDIUM", "HIGH"] | None = None
    risk_policy_version: str | None = None
    dependency_analysis: dict = Field(default_factory=dict)
    affected_steps: list[str] = Field(default_factory=list)
    assessed_at: datetime | None = None


class IncidentList(BaseModel):
    items: list[IncidentDetail]
    limit: int
    offset: int


class DependencyNode(BaseModel):
    id: str
    service: str
    state: str
    affected: bool
    record: dict


class DependencyEdge(BaseModel):
    source: str
    target: str


class DependencyAnalysis(BaseModel):
    graph_version: str
    failed_step: str | None
    scope: str
    nodes: list[DependencyNode]
    edges: list[DependencyEdge]
    topological_order: list[str]
    affected_steps: list[str]
    affected_count: int
    total_steps: int
    affected_fraction: float
    reverse_completed_candidates: list[str]
    affected_record_refs: list[dict]
    candidate_note: str


class AssessmentDetail(BaseModel):
    assessment_id: UUID
    incident_id: UUID
    policy_version: str
    risk_score: float
    risk_tier: Literal["LOW", "MEDIUM", "HIGH"]
    risk_factors: dict
    dependency_analysis: DependencyAnalysis
    assessed_at: datetime


class AssessmentList(BaseModel):
    incident_id: UUID
    items: list[AssessmentDetail]


class RiskPolicyUpdate(RiskPolicy):
    model_config = ConfigDict(extra="forbid")
    expected_policy_version: str = Field(min_length=1, max_length=80)


class RiskPolicyResponse(BaseModel):
    policy_version: str
    activated_at: datetime
    settings: dict


class PlanCandidate(BaseModel):
    plan_id: UUID
    plan_type: str
    action_list: list[dict]
    snapshot_hash: str
    score: float | None
    status: Literal["ELIGIBLE", "REJECTED", "SELECTED", "EXECUTED", "STALE"]
    persisted_status: str
    reason: dict
    policy_version: str
    simulation_result: dict
    components: dict
    created_at: datetime
    execution_run_id: UUID | None = None
    execution_state: str | None = None


class RecoverySimulation(BaseModel):
    simulation_id: UUID
    incident_id: UUID
    snapshot_hash: str
    snapshot_stable: bool
    policy_version: str
    recommended_plan_id: UUID | None
    recommendation_reason: str
    recommendation_note: str
    created_at: datetime
    fresh: bool
    advisory_only: bool
    snapshot: dict
    candidates: list[PlanCandidate]


class ExecutePlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    expected_snapshot_version: str = Field(pattern=r"^[0-9a-f]{64}$", validation_alias=AliasChoices("expected_snapshot_version", "expected_snapshot_hash"))


class RecoveryRun(BaseModel):
    run_id: UUID
    saga_id: UUID
    incident_id: UUID
    plan_id: UUID
    job_id: UUID
    state: Literal["QUEUED", "RUNNING", "WAITING", "VERIFIED", "MANUAL_REQUIRED", "STALE", "DEFERRED"]
    approved_by: str
    policy_version: str
    snapshot_hash: str
    error_code: str | None
    verification: dict | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    actions: list[dict]
    attempts: list[dict]


class PredictionDetail(BaseModel):
    prediction_id: UUID
    service: Literal["order", "inventory", "payment"]
    window_end: datetime
    horizon_s: int
    probability: float | None
    threshold: float | None
    model_version: str
    mode: Literal["MODEL", "DETERMINISTIC"]
    warning: bool
    observed_warning: bool
    observed_reason: str | None
    reason: str
    feature_json: dict
    data_quality: dict
    created_at: datetime
    age_s: float
    is_stale: bool
    current_probability: float | None
    current_warning: bool | None


class PredictionList(BaseModel):
    items: list[PredictionDetail]
    advisory_only: bool = True


class ModelStatus(BaseModel):
    available: bool
    reason: str | None
    metadata: dict | None
    advisory_only: bool = True


class ReviewRequest(ExecutePlanRequest):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=500)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=500)

