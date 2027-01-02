"""Phase 10 API: operations, recovery, experiments and release evidence."""
from contextlib import asynccontextmanager
from uuid import UUID
from secrets import compare_digest
from typing import Literal
from fastapi import FastAPI, HTTPException, Response, Header, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app import __version__
from app.config import load_settings, ROOT
from app.db import make_engines, dispose_engines
from app.health import readiness
from app.schemas import (Readiness, Catalog, CheckoutRequest, CheckoutAccepted, SagaDetail,
                         TimelineResponse, ErrorResponse, FaultRequest, FaultArmed,
                         IncidentDetail, IncidentList, DependencyAnalysis, AssessmentList,
                         RiskPolicyUpdate, RiskPolicyResponse, RecoverySimulation, ExecutePlanRequest, RecoveryRun,
                         PredictionList, ModelStatus, SagaState)
from app.coordinator import Coordinator
from app.services.commands import DomainRejected
from app.seed import require_demo
from app.faults import arm_fault
from app.risk import RiskPolicy
from app.risk_store import active_policy, activate_policy, graph_for_saga
from app.dependency import InvalidGraph
from app.plan_store import simulate, get_simulation
from app.planner import SimulationRejected
from app.recovery import approve, decide, get_execution
from app.reviews import list_reviews, incident_report
from app.schemas import ReviewRequest, ReviewDecision
from app.prediction.monitoring import collect, list_predictions
from app.prediction.infer import load_model
from app.dashboard import overview, sagas, audit_history
from app.experiments.reports import list_reports, read_report, RESULTS_DIR
from app.release import release_evidence
from app.insights import replay, watch, rehearse
from app.discovery import source_list, discover, DiscoveryError
from app.workspaces import router as workspace_router
from pathlib import Path


def create_app(settings=None, engines=None, workspace_dir=None) -> FastAPI:
    settings = settings or load_settings()
    engines = engines or make_engines(settings)
    coordinator = Coordinator(engines)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        dispose_engines(engines)

    api = FastAPI(title="DataAfterlife", version=__version__,
                  description="Phase 10 - evidence-driven recovery, predictive warning, experiments and faculty demonstration.",
                  lifespan=lifespan)

    api.include_router(workspace_router(Path(workspace_dir) if workspace_dir is not None else ROOT / "artifacts" / "workspaces"))

    @api.get("/")
    def root():
        return {"project": "DataAfterlife", "version": __version__,
                "phase": 10, "docs": "/docs", "readiness": "/health/ready", "dashboard": "/dashboard/"}

    @api.get("/health/live")
    def live():
        return {"status": "alive", "version": __version__}

    @api.get("/health/ready", response_model=Readiness,
             responses={503: {"model": Readiness, "description": "One or more stores not ready"}})
    @api.get("/api/v1/health", response_model=Readiness,
             responses={503: {"model": Readiness, "description": "One or more stores not ready"}})
    def ready(response: Response):
        result = readiness(settings, engines)
        response.status_code = 200 if result["ready"] else 503
        return result

    @api.get("/api/v1/catalog", response_model=Catalog)
    def catalog():
        try:
            with engines["order"].connect() as conn:
                rows = conn.execute(text(
                    "SELECT sku, name, price_minor, currency FROM products WHERE active ORDER BY sku"
                )).mappings().all()
            with engines["inventory"].connect() as conn:
                stock = {r.sku: r.available for r in conn.execute(text(
                    "SELECT sku, available FROM stock"
                ))}
        except SQLAlchemyError:
            raise HTTPException(503, "Catalogue or inventory database unavailable.") from None
        return {"items": [dict(row, available=stock.get(row["sku"])) for row in rows]}

    def api_rejection(exc: DomainRejected):
        codes = {
            "REVIEW_REQUIRED": (409, "Use the operator request and administrator review workflow."),
            "REQUEST_EXISTS": (409, "Check the approval inbox or simulate a new plan."),
            "REQUEST_NOT_FOUND": (404, "Recovery request not found."),
            "REVIEW_CLOSED": (409, "This request is no longer open."),
            "DISTINCT_REVIEWER_REQUIRED": (409, "A different administrator must review this request."),
            "REPLAY_CONFLICT": (409, "Receipt and event evidence disagree. Replay paused."),
            "IDEMPOTENCY_KEY_CONFLICT": (409, "Idempotency key was already used for a different checkout."),
            "UNKNOWN_DEMO_CUSTOMER": (422, "Unknown demo customer."),
            "UNKNOWN_SKU": (422, "SKU is not in the active catalogue."),
            "ORDER_AMOUNT_TOO_LARGE": (422, "Order amount is outside the supported range."),
            "SAGA_NOT_FOUND": (404, "Saga was not found."),
            "CHECKOUT_ALREADY_EXISTS": (409, "Arm the fault before submitting the checkout."),
            "FAULT_ALREADY_ARMED": (409, "A fault has already been armed for this checkout key."),
            "INVALID_FAULT": (422, "Fault configuration is outside the demo limits."),
            "POLICY_VERSION_CONFLICT": (409, "Active policy changed. Read the latest policy and retry."),
            "RISK_POLICY_NOT_INITIALIZED": (503, "Risk policy has not been initialized; run setup."),
            "INCIDENT_NOT_FOUND": (404, "Incident not found."),
            "INCIDENT_ALREADY_RESOLVED": (409, "Incident is already resolved; view historical plans instead."),
            "SIMULATION_NOT_FOUND": (404, "No matching simulation found."),
            "PLAN_NOT_FOUND": (404, "Plan not found for incident."),
            "RECOVERY_RUN_NOT_FOUND": (404, "Recovery execution not found."),
            "STALE_PLAN": (409, "Snapshot or policy changed. Re-simulate before execution."),
            "UNSAFE_PLAN": (409, "Plan no longer satisfies the safety gates."),
            "RECOVERY_CONFLICT": (409, "Incident is closed, has a worker or an active/partially executed recovery. Review evidence first."),
            "MONITOR_BUSY": (409, "A telemetry sample is already being recorded. Try again shortly."),
        }
        status, message = codes.get(exc.code, (409, "Checkout rejected."))
        return HTTPException(status, {"code": exc.code, "message": message})

    def unavailable():
        return HTTPException(503, {"code": "DATABASE_UNAVAILABLE",
                                   "message": "Database unavailable. Retry the same key to query the existing intent."})

    readers = ("admin", "operator", "auditor")

    def authorize(x_admin_token: str | None, *allowed):
        try:
            require_demo(settings)
        except RuntimeError:
            raise HTTPException(403, {"code": "DEMO_MODE_REQUIRED", "message": "Demo mode required."}) from None
        tokens = {"admin": settings.admin_token, **settings.role_tokens}
        matches = [name for name, secret in tokens.items() if secret and x_admin_token
                   and compare_digest(secret.encode(), x_admin_token.encode())]
        if len(matches) != 1:
            raise HTTPException(403, {"code": "ADMIN_REQUIRED", "message": "A valid, unique demo token is required."})
        name = matches[0]
        role = "admin" if name == "reviewer" else name
        if role not in allowed:
            raise HTTPException(403, {"code": "ROLE_REQUIRED", "message": "This role cannot perform that action."})
        return {"actor": "demo-" + name, "role": role}

    def require_admin(token):
        return authorize(token, "admin")["actor"]

    @api.post("/api/v1/checkouts", status_code=202, response_model=CheckoutAccepted,
              responses={409: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
    def checkout(request: CheckoutRequest):
        try:
            require_demo(settings)
        except RuntimeError:
            raise HTTPException(403, {"code": "DEMO_MODE_REQUIRED", "message": "Only isolated demo mode is allowed."}) from None
        try:
            result, new = coordinator.submit(request)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None
        # The separate worker picks the atomically persisted job.
        return result

    @api.get("/api/v1/sagas/{saga_id}", response_model=SagaDetail,
             responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
    def saga_detail(saga_id: UUID):
        try:
            return coordinator.detail(saga_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/sagas/{saga_id}/timeline", response_model=TimelineResponse,
             responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
    def saga_timeline(saga_id: UUID):
        try:
            return coordinator.timeline(saga_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.post("/api/v1/admin/faults", status_code=201, response_model=FaultArmed,
              responses={403: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
    def configure_fault(request: FaultRequest, x_admin_token: str | None = Header(default=None)):
        actor = require_admin(x_admin_token)
        try:
            return arm_fault(engines["control"], request.idempotency_key,
                             request.scenario, request.count, request.ttl_s, actor=actor)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/incidents", response_model=IncidentList)
    def incidents(unresolved_only: bool = False, status: Literal["OPEN", "WAITING", "MANUAL_REQUIRED", "RESOLVED"] | None = None,
                  tier: Literal["LOW", "MEDIUM", "HIGH"] | None = None,
                  limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0)):
        try:
            with engines["control"].connect() as conn:
                rows = conn.execute(text(
                    "SELECT incident_id,saga_id,error_type,status,failed_step,detected_at,resolved_at,risk_score,risk_factors,"
                    "risk_tier,risk_policy_version,dependency_analysis,assessed_at,"
                    "COALESCE(dependency_analysis->'affected_steps','[]'::jsonb) AS affected_steps "
                    "FROM incidents WHERE (CAST(:status AS text) IS NULL OR status=:status) "
                    "AND (NOT :only_active OR status<>'RESOLVED') "
                    "AND (CAST(:tier AS text) IS NULL OR risk_tier=:tier) "
                    "ORDER BY risk_score DESC NULLS LAST,detected_at,incident_id LIMIT :limit OFFSET :offset"
                ), {"status": status, "tier": tier, "limit": limit, "offset": offset, "only_active": unresolved_only}).mappings().all()
            return {"items": [dict(row) for row in rows], "limit": limit, "offset": offset}
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/incidents/{incident_id}", response_model=IncidentDetail)
    def incident_detail(incident_id: UUID):
        try:
            with engines["control"].connect() as conn:
                row = conn.execute(text(
                    "SELECT incident_id,saga_id,error_type,status,failed_step,detected_at,resolved_at,risk_score,risk_factors,"
                    "risk_tier,risk_policy_version,dependency_analysis,assessed_at,"
                    "COALESCE(dependency_analysis->'affected_steps','[]'::jsonb) AS affected_steps "
                    "FROM incidents WHERE incident_id=:id"
                ), {"id": incident_id}).mappings().one_or_none()
        except SQLAlchemyError:
            raise unavailable() from None
        if row is None:
            raise HTTPException(404, {"code": "INCIDENT_NOT_FOUND", "message": "Incident not found."})
        return dict(row)

    @api.get("/api/v1/incidents/{incident_id}/assessments", response_model=AssessmentList)
    def assessment_history(incident_id: UUID):
        try:
            with engines["control"].connect() as conn:
                exists = conn.execute(text("SELECT incident_id FROM incidents WHERE incident_id=:id"),
                                      {"id": incident_id}).scalar_one_or_none()
                if exists is None:
                    raise HTTPException(404, {"code": "INCIDENT_NOT_FOUND", "message": "Incident not found."})
                rows = conn.execute(text(
                    "SELECT assessment_id,incident_id,policy_version,risk_score,risk_tier,risk_factors,"
                    "dependency_analysis,assessed_at FROM incident_assessments WHERE incident_id=:id "
                    "ORDER BY assessed_at,assessment_id"
                ), {"id": incident_id}).mappings().all()
            return {"incident_id": incident_id, "items": [dict(row) for row in rows]}
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/sagas/{saga_id}/dependencies", response_model=DependencyAnalysis)
    def dependencies(saga_id: UUID):
        try:
            with engines["control"].connect() as conn:
                return graph_for_saga(conn, saga_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except InvalidGraph:
            raise HTTPException(409, {"code": "INVALID_DEPENDENCY_GRAPH",
                                      "message": "Persisted steps do not form the expected valid graph."}) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/policies/active", response_model=RiskPolicyResponse)
    def current_policy():
        try:
            with engines["control"].connect() as conn:
                return active_policy(conn)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError):
            raise unavailable() from None

    @api.post("/api/v1/admin/risk-policy", status_code=201, response_model=RiskPolicyResponse)
    def update_risk_policy(request: RiskPolicyUpdate, x_admin_token: str | None = Header(default=None)):
        actor = require_admin(x_admin_token)
        policy = RiskPolicy.model_validate(request.model_dump(exclude={"expected_policy_version"}))
        try:
            with engines["control"].begin() as conn:
                return activate_policy(conn, request.expected_policy_version, policy, actor=actor)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError):
            raise unavailable() from None

    @api.post("/api/v1/incidents/{incident_id}/simulate", status_code=201, response_model=RecoverySimulation)
    def simulate_incident(incident_id: UUID, x_admin_token: str | None = Header(default=None)):
        """Persist advisory alternatives, without invoking any business command."""
        actor = authorize(x_admin_token, "operator", "admin")["actor"]
        try:
            return simulate(engines, incident_id, actor=actor)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError, SimulationRejected):
            raise HTTPException(503, {"code": "SIMULATION_UNAVAILABLE", "message": "Snapshot or policy unavailable; no business command executed."}) from None

    @api.get("/api/v1/incidents/{incident_id}/plans", response_model=RecoverySimulation)
    def recovery_plans(incident_id: UUID, simulation_id: UUID | None = None,
                       x_admin_token: str | None = Header(default=None)):
        """Read the latest or a historical plan batch with a current freshness check."""
        authorize(x_admin_token, *readers)
        try:
            return get_simulation(engines, incident_id, simulation_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError):
            raise unavailable() from None

    def reviewed(operation):
        try:
            return operation()
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError, SimulationRejected):
            raise unavailable() from None

    @api.post("/api/v1/incidents/{incident_id}/requests", status_code=201)
    def request_review(incident_id: UUID, request: ReviewRequest, x_admin_token: str | None = Header(default=None)):
        actor = authorize(x_admin_token, "operator")["actor"]
        return reviewed(lambda: approve(engines, incident_id, request.plan_id, request.expected_snapshot_version,
                                        mode="request", actor=actor, reason=request.reason))

    @api.get("/api/v1/approvals")
    def approvals(response: Response, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                  x_admin_token: str | None = Header(default=None)):
        authorize(x_admin_token, *readers)
        response.headers["Cache-Control"] = "no-store"
        return reviewed(lambda: list_reviews(engines["control"], offset, limit))

    @api.post("/api/v1/approvals/{request_id}/decision")
    def decision(request_id: UUID, request: ReviewDecision, x_admin_token: str | None = Header(default=None)):
        actor = require_admin(x_admin_token)
        return reviewed(lambda: decide(engines, request_id, actor, request.decision, request.reason))

    @api.get("/api/v1/incidents/{incident_id}/report")
    def report(incident_id: UUID, response: Response, x_admin_token: str | None = Header(default=None)):
        authorize(x_admin_token, *readers)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Disposition"] = f'attachment; filename="incident-{incident_id}.json"'
        return reviewed(lambda: incident_report(engines["control"], incident_id))

    @api.post("/api/v1/incidents/{incident_id}/execute", status_code=202, response_model=RecoveryRun)
    def execute_plan(incident_id: UUID, request: ExecutePlanRequest, x_admin_token: str | None = Header(default=None)):
        actor = require_admin(x_admin_token)
        try:
            return approve(engines, incident_id, request.plan_id, request.expected_snapshot_version, actor=actor)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except (SQLAlchemyError, ValueError, SimulationRejected):
            raise unavailable() from None

    @api.get("/api/v1/recovery-runs/{run_id}", response_model=RecoveryRun)
    def recovery_status(run_id: UUID, x_admin_token: str | None = Header(default=None)):
        authorize(x_admin_token, *readers)
        try:
            return get_execution(engines, run_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/predictions", response_model=PredictionList)
    def predictions(service: Literal["order", "inventory", "payment"] | None = None,
                    limit: int = Query(default=60, ge=1, le=200), latest: bool = False):
        try:
            return {"items": list_predictions(engines, service, limit, latest)}
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/model", response_model=ModelStatus)
    def model_status():
        package, manifest, reason = load_model()
        return {"available": package is not None, "reason": reason, "metadata": manifest}

    @api.post("/api/v1/admin/predictions/refresh", response_model=PredictionList)
    def refresh_predictions(x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        try:
            return {"items": collect(settings, engines)}
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/dashboard")
    @api.get("/api/v1/metrics")
    def dashboard(hours: int = Query(default=24, ge=1, le=720)):
        try:
            with engines["control"].connect() as conn:
                return overview(conn.execution_options(isolation_level="REPEATABLE READ"), hours)
        except SQLAlchemyError:
            raise unavailable() from None

    def catalog_response(response, token, operation):
        require_admin(token)
        response.headers["Cache-Control"] = "no-store"
        try:
            return operation()
        except DiscoveryError as exc:
            raise HTTPException(422, str(exc)) from None
        except Exception:
            # Database messages can include addresses, account names or query text.
            raise HTTPException(503, "Discovery failed. Check the source configuration, driver and read privileges.") from None

    @api.get("/api/v1/admin/schema-sources")
    def list_sources(response: Response, x_admin_token: str | None = Header(default=None)):
        return catalog_response(response, x_admin_token, lambda: {"items": source_list()})

    @api.get("/api/v1/admin/schema-sources/{source}/schema")
    def inspect_source(source: str, response: Response, x_admin_token: str | None = Header(default=None)):
        return catalog_response(response, x_admin_token, lambda: discover(engines, source))

    @api.get("/api/v1/watch")
    def consistency_watch(offset: int = Query(default=0, ge=0)):
        try:
            return watch(engines, offset)
        except SQLAlchemyError:
            raise HTTPException(503, "Scan incomplete. All four stores must be available.") from None

    @api.get("/api/v1/sagas/{saga_id}/replay")
    def replay_checkout(saga_id: UUID):
        try:
            return replay(engines, saga_id)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise HTTPException(503, "Replay requires all four journals.") from None

    @api.get("/api/v1/incidents/{incident_id}/sandbox")
    def preview_recovery(incident_id: UUID, scenario: Literal[
            "baseline", "no_compensation", "deadline", "payment_offline"] = "baseline"):
        try:
            return rehearse(engines, incident_id, scenario)
        except DomainRejected as exc:
            raise api_rejection(exc) from None
        except SQLAlchemyError:
            raise HTTPException(503, "Could not read recovery evidence.") from None

    @api.get("/api/v1/sagas")
    def list_sagas(state: SagaState | None = None, search: str = Query(default="", max_length=100),
                   limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0)):
        try:
            with engines["control"].connect() as conn:
                return sagas(conn.execution_options(isolation_level="REPEATABLE READ"), state, search.strip(), limit, offset)
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/admin/session")
    def admin_session(x_admin_token: str | None = Header(default=None)):
        identity = authorize(x_admin_token, *readers)
        return {"authorized": True, **identity, "demo_mode": True}

    @api.get("/api/v1/admin/audit")
    def audit(limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
              x_admin_token: str | None = Header(default=None)):
        authorize(x_admin_token, "admin", "auditor")
        try:
            with engines["control"].connect() as conn:
                return audit_history(conn.execution_options(isolation_level="REPEATABLE READ"), limit, offset)
        except SQLAlchemyError:
            raise unavailable() from None

    @api.get("/api/v1/experiments")
    def experiments():
        # Read-only results from the separate benchmark project; no live DB writes.
        return {"items": list_reports(), "source": "MEASURED_ISOLATED_POSTGRESQL"}

    @api.get("/api/v1/experiments/{experiment_id}")
    def experiment_report(experiment_id: UUID):
        report = read_report(experiment_id)
        if report is None:
            raise HTTPException(404, {"code": "EXPERIMENT_NOT_FOUND", "message": "No measured report for this experiment."})
        return report

    @api.get("/api/v1/experiments/{experiment_id}/export/{kind}")
    def experiment_export(experiment_id: UUID, kind: Literal["cases", "strategies", "scenarios", "paired", "report", "plots"]):
        if read_report(experiment_id) is None:
            raise HTTPException(404, "Experiment not found.")
        filename = "report.json" if kind == "report" else "plots.html" if kind == "plots" else kind + ".csv"
        path = RESULTS_DIR / str(experiment_id) / filename
        if not path.is_file():
            raise HTTPException(404, "No measured rows to export yet.")
        return FileResponse(path, filename=f"dataafterlife-{str(experiment_id)[:8]}-{filename}",
                            media_type="application/json" if kind == "report" else "text/html" if kind == "plots" else "text/csv")

    @api.get("/api/v1/release/evidence")
    def faculty_evidence():
        return release_evidence()

    dist = ROOT / "frontend" / "dist"
    if (dist / "index.html").is_file():
        api.mount("/dashboard", StaticFiles(directory=dist, html=True), name="dashboard")
    else:
        @api.get("/dashboard/", response_class=HTMLResponse)
        def unbuilt_dashboard():
            return HTMLResponse("<h1>Dashboard not built</h1><p>Run npm install and npm run build from frontend, then restart the API.</p>", status_code=503)

    return api


app = create_app()

