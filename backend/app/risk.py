"""SRS 8.3: interpretable priority (not a probability or permission to mutate)."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from pydantic import BaseModel, Field, ConfigDict, model_validator

FACTOR_NAMES = ("amount", "sla", "impact", "dependency", "uncertainty")
DEFAULT_WEIGHTS = {"amount": 0.25, "sla": 0.20, "impact": 0.25, "dependency": 0.15, "uncertainty": 0.15}


class RiskWeights(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    amount: float = Field(ge=0, le=1)
    sla: float = Field(ge=0, le=1)
    impact: float = Field(ge=0, le=1)
    dependency: float = Field(ge=0, le=1)
    uncertainty: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_sum(self):
        total = sum(Decimal(str(v)) for v in self.model_dump().values())
        if abs(total - Decimal("1")) > Decimal("0.000000001"):
            raise ValueError("Risk weights must sum to 1.")
        return self


class RiskPolicy(BaseModel):
    model_config = ConfigDict(extra="ignore")
    amount_threshold_minor: int = Field(strict=True, gt=0, le=2**63 - 1)
    sla_ms: int = Field(strict=True, gt=0, le=3_600_000)
    risk_weights: RiskWeights


def tier(score: float) -> str:
    if not isfinite(score) or not 0 <= score <= 100:
        raise ValueError("Risk score must be in [0, 100].")
    return "LOW" if score < 40 else "MEDIUM" if score < 70 else "HIGH"


def _d(value):
    return Decimal(str(value))


def calculate_risk(*, policy: RiskPolicy, amount_minor: int, elapsed_ms: int,
                   impact: float, affected_count: int, total_steps: int, uncertainty: float) -> dict:
    if amount_minor < 0 or elapsed_ms < 0 or total_steps <= 0 or not 0 <= affected_count <= total_steps:
        raise ValueError("Invalid risk inputs.")
    if not all(isfinite(value) and 0 <= value <= 1 for value in (impact, uncertainty)):
        raise ValueError("Normalized impact/uncertainty must be in [0,1].")
    factors = {
        "amount": min(_d(amount_minor) / _d(policy.amount_threshold_minor), Decimal(1)),
        "sla": min(_d(elapsed_ms) / _d(policy.sla_ms), Decimal(1)),
        "impact": _d(impact),
        "dependency": _d(affected_count) / _d(total_steps),
        "uncertainty": _d(uncertainty),
    }
    weights = policy.risk_weights.model_dump()
    # Normalize the tolerated floating-point sum to exactly one for reliable
    # upper bounds, and use the effective weights for the displayed decomposition.
    total = sum(_d(v) for v in weights.values())
    effective = {key: _d(weights[key]) / total for key in FACTOR_NAMES}
    contributions = {key: 100 * factors[key] * effective[key] for key in FACTOR_NAMES}
    score = float(sum(contributions.values()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "risk_score": score, "risk_tier": tier(score),
        "factors": {key: float(value) for key, value in factors.items()},
        "weights": {key: float(value) for key, value in effective.items()},
        "contributions": {key: float(value.quantize(Decimal("0.0001"))) for key, value in contributions.items()},
        "inputs": {"amount_minor": amount_minor, "amount_threshold_minor": policy.amount_threshold_minor,
                   "elapsed_ms": elapsed_ms, "sla_ms": policy.sla_ms,
                   "affected_count": affected_count, "total_steps": total_steps},
    }


def impact_and_uncertainty(states: dict[str, str], failed_step: str, error_code: str) -> dict:
    completed = [name for name, state in states.items() if state == "SUCCEEDED"]
    uncertain = [name for name, state in states.items() if state in ("DISPATCHED", "UNKNOWN")]
    # Impact policy: possible or acknowledged captured payment is critical.
    if (states.get("CAPTURE_PAYMENT") in ("SUCCEEDED", "DISPATCHED", "UNKNOWN")
            or failed_step == "VERIFY_CHECKOUT"):
        impact, impact_reason = 1.0, "Payment effect may exist or cross-store verification is affected."
    elif completed or uncertain:
        impact, impact_reason = 0.5, "Checkout has acknowledged or uncertain prior effects and is delayed."
    else:
        impact, impact_reason = 0.0, "No acknowledged or uncertain business effect."
    read_uncertainty = error_code in (
        "DB_OUTCOME_UNKNOWN", "DB_TIMEOUT", "SERVICE_UNAVAILABLE",
        "AUTHORITATIVE_READ_UNAVAILABLE", "RECHECK_LIMIT_EXHAUSTED",
    )
    if uncertain or read_uncertainty:
        uncertainty = 0.5 if completed else 1.0
        reason = "Some prior effects acknowledged; remaining effects or reads are uncertain." if completed else (
            "No acknowledged effects and an action or authoritative read remains uncertain.")
    else:
        uncertainty, reason = 0.0, "No dispatched/unknown step or unresolved read in recorded evidence."
    return {"impact": impact, "impact_reason": impact_reason,
            "uncertainty": uncertainty, "uncertainty_reason": reason,
            "acknowledged_steps": completed, "uncertain_steps": uncertain}


def assess(*, policy: RiskPolicy, policy_version: str, frozen: dict, started_at: datetime,
           assessed_at: datetime, graph: dict, states: dict[str, str], failed_step: str,
           error_code: str) -> dict:
    evidence = impact_and_uncertainty(states, failed_step, error_code)
    result = calculate_risk(policy=policy, amount_minor=frozen["amount_minor"],
                            elapsed_ms=max(0, int((assessed_at - started_at).total_seconds() * 1000)),
                            impact=evidence["impact"], affected_count=graph["affected_count"],
                            total_steps=graph["total_steps"], uncertainty=evidence["uncertainty"])
    result.update(policy_version=policy_version, assessed_at=assessed_at.isoformat(),
                  graph_version=graph["graph_version"], error_type=error_code, failed_step=failed_step,
                  evidence=evidence,
                  interpretation="Business priority score, not a failure probability or execution authorization.")
    return result
