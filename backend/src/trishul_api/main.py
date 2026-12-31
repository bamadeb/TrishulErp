import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import Engine, text

from trishul_api.auth.cognito_secret import apply_cognito_secret
from trishul_api.auth.identity import IdentityProvider, create_identity_provider
from trishul_api.auth.tokens import TokenVerifier, create_token_verifier
from trishul_api.auth.users import UserDirectory, database_user_loader
from trishul_api.common.errors import STANDARD_ERROR_RESPONSES, install_error_handlers, problem
from trishul_api.common.rate_limit import install_rate_limits
from trishul_api.common.security import install_security_headers
from trishul_api.config import Settings, get_settings
from trishul_api.db import create_db_engine
from trishul_api.modules.acc.router import router as acc_router
from trishul_api.modules.alerts.router import router as alerts_router
from trishul_api.modules.core.brands.router import router as brands_router
from trishul_api.modules.core.company_documents.router import router as company_documents_router
from trishul_api.modules.core.compliance.router import router as compliance_router
from trishul_api.modules.core.complaints.router import router as complaints_router
from trishul_api.modules.core.customers.router import router as customers_router
from trishul_api.modules.core.devices.router import router as devices_router
from trishul_api.modules.core.documents.router import router as documents_router
from trishul_api.modules.core.employees.router import router as employees_router
from trishul_api.modules.core.roles.router import router as roles_router
from trishul_api.modules.core.router import router as core_router
from trishul_api.modules.core.teams.router import router as teams_router
from trishul_api.modules.core.users.router import router as users_router
from trishul_api.modules.core.warehouses.router import router as warehouses_router
from trishul_api.modules.hr.assets.router import router as assets_router
from trishul_api.modules.hr.attendance.router import router as attendance_router
from trishul_api.modules.hr.biometric.router import router as biometric_router
from trishul_api.modules.hr.face_attendance.router import router as face_attendance_router
from trishul_api.modules.hr.leave.router import router as leave_router
from trishul_api.modules.hr.organization.router import router as organization_router
from trishul_api.modules.hr.payroll.router import router as salary_component_router
from trishul_api.modules.hr.performance.router import router as performance_router
from trishul_api.modules.hr.rewards.router import router as rewards_router
from trishul_api.modules.hr.recruitment.router import router as recruitment_router
from trishul_api.modules.hr.former_employees.router import router as former_employees_router
from trishul_api.modules.hr.transfer.router import router as employee_transfer_router
from trishul_api.modules.hr.separation.router import router as separation_router
from trishul_api.modules.hr.reporting.router import router as reporting_router
from trishul_api.modules.hr.tada.router import router as tada_router
from trishul_api.modules.hr.team.router import router as team_router
from trishul_api.modules.inv.barcode_router import router as inv_barcode_router
from trishul_api.modules.inv.binmove_router import router as inv_binmove_router
from trishul_api.modules.inv.count_router import router as inv_count_router
from trishul_api.modules.inv.issue_router import router as inv_issue_router
from trishul_api.modules.inv.item_list_import_router import router as inv_item_imports_router
from trishul_api.modules.inv.item_router import router as inv_items_router
from trishul_api.modules.inv.masters_router import router as inv_masters_router
from trishul_api.modules.inv.planning_router import router as inv_planning_router
from trishul_api.modules.inv.price_import_router import router as inv_price_imports_router
from trishul_api.modules.inv.reservation_router import router as inv_reservation_router
from trishul_api.modules.inv.stock_router import router as inv_stock_router
from trishul_api.modules.inv.storage_router import router as inv_storage_router
from trishul_api.modules.presales.router import router as presales_router
from trishul_api.modules.pur.router import router as purchases_router
from trishul_api.modules.rpt.router import router as rpt_router
from trishul_api.modules.sal.router import router as sales_router
from trishul_api.modules.service.contracts.router import router as contracts_router
from trishul_api.modules.service.machines.router import router as machines_router
from trishul_api.modules.service.parts.router import router as part_requests_router
from trishul_api.modules.service.reports.router import router as reports_router
from trishul_api.modules.service.router import router as service_router
from trishul_api.modules.service.scheduling.router import router as schedule_router
from trishul_api.modules.service.sla_rules.router import router as sla_rules_router
from trishul_api.modules.trk.router import router as trk_router
from trishul_api.secrets import SecretProvider, create_secret_provider

# One router per module. A new module is added here and nowhere else.
V1_ROUTERS: list[APIRouter] = [
    core_router,
    acc_router,
    users_router,
    roles_router,
    teams_router,
    employees_router,
    customers_router,
    brands_router,
    company_documents_router,
    compliance_router,
    assets_router,
    alerts_router,
    devices_router,
    documents_router,
    complaints_router,
    warehouses_router,
    service_router,
    reports_router,
    part_requests_router,
    machines_router,
    contracts_router,
    schedule_router,
    sla_rules_router,
    presales_router,
    organization_router,
    reporting_router,
    attendance_router,
    face_attendance_router,
    biometric_router,
    leave_router,
    salary_component_router,
    performance_router,
    rewards_router,
    recruitment_router,
    separation_router,
    former_employees_router,
    employee_transfer_router,
    tada_router,
    team_router,
    trk_router,
    inv_masters_router,
    inv_items_router,
    inv_item_imports_router,
    inv_price_imports_router,
    inv_storage_router,
    inv_barcode_router,
    inv_binmove_router,
    inv_count_router,
    inv_issue_router,
    inv_planning_router,
    inv_reservation_router,
    inv_stock_router,
    purchases_router,
    sales_router,
    rpt_router,
]


def _lift_fastapi_field_cache_limit() -> None:
    """FastAPI keeps the fields of query and body models in an lru_cache of 128 entries. With more models than that
    (this API has several hundred) entries are evicted while the OpenAPI document is built and generation fails
    with a KeyError. An unbounded cache is the same cache without the failure."""
    import sys
    from functools import cache

    from fastapi._compat import v2

    original = v2.get_cached_model_fields
    if not hasattr(original, "cache_info") or original.cache_info().maxsize is None:
        return
    unbounded = cache(original.__wrapped__)  # type: ignore[attr-defined]
    for module in list(sys.modules.values()):
        if getattr(module, "get_cached_model_fields", None) is original:
            module.get_cached_model_fields = unbounded  # type: ignore[attr-defined]


def create_api_v1(settings: Settings) -> FastAPI:
    """Version 1 of the API, mounted at settings.api_prefix. Its OpenAPI paths are relative to that
    prefix (/me, /svc/service-calls), so the generated Angular client uses apiBaseUrl as its root.
    A breaking change goes into a v2 app mounted beside it."""
    _lift_fastapi_field_cache_limit()
    api = FastAPI(
        title="Trishul ERP API",
        version="1.0.0",
        docs_url="/docs" if settings.environment != "prod" else None,
        redoc_url=None,
        # Operation ids = function names, so the generated client reads listServiceCalls(), me(), ...
        generate_unique_id_function=lambda route: route.name,
    )
    install_error_handlers(api)
    for router in V1_ROUTERS:
        api.include_router(router, responses=STANDARD_ERROR_RESPONSES)
    return api


def create_app(
    settings: Settings | None = None,
    engine: Engine | None = None,
    token_verifier: TokenVerifier | None = None,
    identity_provider: IdentityProvider | None = None,
    secret_provider: SecretProvider | None = None,
) -> FastAPI:
    """Application factory and composition root. Tests pass their own engine, token verifier, identity
    provider and secret provider."""
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    api = create_api_v1(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        secrets = secret_provider or create_secret_provider(settings)
        # Fill the Cognito identifiers from Secrets Manager when configured; env values are the fallback.
        resolved = apply_cognito_secret(settings, secrets)
        db_engine = engine or create_db_engine(resolved, secrets)
        app.state.settings = resolved
        app.state.secret_provider = secrets
        app.state.engine = db_engine
        # Request dependencies run inside the mounted API and read its state.
        api.state.settings = resolved
        api.state.secret_provider = secrets
        api.state.engine = db_engine
        api.state.token_verifier = token_verifier or create_token_verifier(resolved)
        api.state.user_directory = UserDirectory(database_user_loader(db_engine), resolved.user_cache_seconds)
        api.state.identity_provider = identity_provider or create_identity_provider(resolved)
        from trishul_api.modules.core.employees.identity import configure_identity

        configure_identity(resolved, secrets)

        # Warm the slow first-request costs in the background so they don't land on a user's first click:
        # the initial DB connection (TLS handshake + login + secret fetch) and the Cognito JWKS fetch.
        # Best-effort and non-blocking: if the database is unreachable at boot, startup still succeeds and
        # the connection is made on the first request instead. In production the load balancer's readiness
        # probe already opens a connection, so this mainly helps local dev and the first call after a deploy.
        async def warm_up() -> None:
            def work() -> None:
                log = logging.getLogger(__name__)
                # Only an engine created here: a supplied one (the tests' shared SQLite connection) is the
                # caller's, and closing a connection on this thread would roll back their open transaction.
                if engine is None:
                    try:
                        with db_engine.connect() as connection:
                            connection.execute(text("SELECT 1"))
                    except Exception:
                        log.warning("Database warm-up skipped; will connect on first request", exc_info=True)
                try:
                    api.state.token_verifier.warm()
                except Exception:
                    log.warning("Token key warm-up skipped; will fetch on first sign-in", exc_info=True)

            await asyncio.to_thread(work)

        warm_task = asyncio.create_task(warm_up())
        try:
            yield
        finally:
            warm_task.cancel()
            with suppress(BaseException):
                await warm_task
            db_engine.dispose()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.api_v1 = api
    if settings.rate_limit_enabled:
        # Before the headers and CORS middleware, so a 429 still carries them.
        install_rate_limits(app, api_prefix=settings.api_prefix)
    install_security_headers(app, docs_paths=(f"{settings.api_prefix}/docs", f"{settings.api_prefix}/openapi.json"))
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "If-Match",
            "X-Branch-Id",
            "X-Principal-Id",
            "X-Client-Platform",
        ],
        expose_headers=["ETag", "Location"],
        max_age=600,
    )
    install_error_handlers(app)
    app.mount(settings.api_prefix, api)

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness for the load balancer; does not touch the database."""
        return {"status": "ok"}

    @app.get("/health/ready", response_model=None)
    def ready() -> object:
        try:
            with app.state.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            logging.getLogger(__name__).exception("Database not reachable")
            return problem(503, "Database not reachable")
        return {"status": "ok"}

    return app
