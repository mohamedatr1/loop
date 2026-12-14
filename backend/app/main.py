from __future__ import annotations
import hashlib, hmac, json, logging, uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, text, update
from sqlalchemy.orm import Session

from . import models
from .config import get_settings
from .db import Base, SessionLocal, get_db, make_engine
from .redaction import RedactionError, redact
from .security import audit, check_rate, get_credential, hash_key, hash_password, mint_key, mint_session_token, require_project, resolve_actor, verify_password
from . import evaluators as ev_engine
from .replay import compare_executions, live_simulation, recorded_replay
from .gates import evaluate_gate
from .storage import contains_reserved_ref, make_storage, maybe_offload, resolve
from .netguard import is_blocked_destination
from .version import __version__
from .judge import run_judge

import time as _time_mod
_started_at = _time_mod.time()

log = logging.getLogger("loop")
logging.basicConfig(level=logging.INFO, format='{"logger":"%(name)s","level":"%(levelname)s","msg":"%(message)s"}')

KNOWN_EVENT_TYPES = {"execution.start", "execution.finish", "span.start", "span.finish",
                     "model.request", "model.response", "tool.request", "tool.response",
                     "error", "retry", "note"}
# USD per 1M tokens (input, output) — estimates, always flagged as estimated.
PRICING_PER_1M = {"gpt-4o-mini": (0.15, 0.60), "gpt-4o": (2.50, 10.0), "claude-3-5-sonnet": (3.0, 15.0)}


def execution_to_dict(e: models.Execution, storage=None) -> dict:
    def _r(v):
        return resolve(v, storage, expected_ns=f"project:{e.project_id}") if storage is not None else v
    return {"id": e.id, "external_id": e.external_id, "project_id": e.project_id,
            "agent_name": e.agent_name, "agent_version": e.agent_version, "model": e.model,
            "environment_name": e.environment_name, "status": e.status,
            "started_at": e.started_at.isoformat() if e.started_at else None,
            "finished_at": e.finished_at.isoformat() if e.finished_at else None,
            "duration_ms": e.duration_ms, "output": _r(e.output), "error": _r(e.error),
            "input": _r(e.input_data), "total_tokens": e.total_tokens,
            "total_cost_usd": e.total_cost_usd, "cost_estimated": e.cost_estimated,
            "input_hash": e.input_hash, "created_at": e.created_at.isoformat() if e.created_at else None}


def event_to_dict(e: models.Event) -> dict:
    return {"id": e.id, "client_event_id": e.client_event_id, "sequence_no": e.sequence_no,
            "type": e.type, "span_id": e.span_id, "parent_span_id": e.parent_span_id,
            "name": e.name, "payload": e.payload,
            "created_at": e.created_at.isoformat() if e.created_at else None}


def get_project_or_404(db: Session, project_id: str) -> models.Project:
    p = db.query(models.Project).filter_by(id=project_id).first()
    if not p:
        raise HTTPException(404, detail={"error": {"code": "not_found", "message": "project not found"}})
    return p


def get_execution(db: Session, project_id: str, execution_id: str) -> models.Execution:
    e = db.query(models.Execution).filter_by(id=execution_id, project_id=project_id).first()
    if not e:
        raise HTTPException(404, detail={"error": {"code": "not_found", "message": "execution not found"}})
    return e


def events_for(db: Session, execution_id: str, storage=None) -> list[dict]:
    rows = (db.query(models.Event).filter_by(execution_id=execution_id)
            .order_by(models.Event.sequence_no).all())
    expected_ns = None
    if storage is not None:
        ex = db.query(models.Execution).filter_by(id=execution_id).first()
        if ex is not None:
            expected_ns = f"project:{ex.project_id}"
    out = []
    for r in rows:
        d = event_to_dict(r)
        if storage is not None:
            d["payload"] = resolve(d["payload"], storage, expected_ns=expected_ns)
        out.append(d)
    return out


def _collect_refs(obj, out: list) -> None:
    """Collect (ns, sha256) storage refs from a STORED payload shape."""
    if isinstance(obj, dict):
        v2 = obj.get("__loop_ref_v2__")
        if isinstance(v2, dict) and isinstance(v2.get("sha256"), str):
            out.append((v2.get("ns") or "project:default", v2["sha256"]))
            return
        legacy = obj.get("__loop_ref__")
        if isinstance(legacy, str):
            out.append((None, legacy))  # None ns = legacy layout
            return
        for v in obj.values():
            _collect_refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_refs(v, out)


def _delete_refs(storage, refs: list) -> int:
    deleted = 0
    for ns, sha in refs:
        try:
            if ns is None:
                if hasattr(storage, "get_legacy"):
                    # legacy layout: delete via ns-scoped path is impossible;
                    # remove through internal helper by treating as default-ns file check
                    from .storage import LocalFileStorage as _LFS
                    if isinstance(storage, _LFS):
                        p = storage._legacy_path_for(sha)
                        if p.exists() and not p.is_symlink():
                            p.unlink(); deleted += 1
                continue
            if storage.delete(sha, ns=ns):
                deleted += 1
        except Exception as e:
            log.warning("blob cleanup failed for a stored reference: %s", type(e).__name__)
    return deleted


# ---------- request schemas ----------
class BootstrapReq(BaseModel):
    org_name: str
    project_name: str
    environment: str = "dev"
    email: str = "owner@localhost"


class ProjectReq(BaseModel):
    name: str
    capture_policy: str = "redacted"
    retention_days: int = 90


class NamedReq(BaseModel):
    name: str
    version: Optional[str] = None


class ApiKeyReq(BaseModel):
    name: str
    role: str = "member"
    expires_days: Optional[int] = None


class IngestEvent(BaseModel):
    client_event_id: str
    sequence_no: int
    type: str
    span_id: Optional[str] = None
    parent_span_id: Optional[str] = None
    name: Optional[str] = None
    payload: dict = Field(default_factory=dict)
    schema_version: int = 1


class IngestReq(BaseModel):
    idempotency_key: Optional[str] = None
    execution: dict
    events: list[IngestEvent]


class DatasetReq(BaseModel):
    name: str


class TestCaseIn(BaseModel):
    case_key: str
    input: dict = Field(default_factory=dict)
    context: dict = Field(default_factory=dict)
    expected: dict = Field(default_factory=dict)
    tags: list = Field(default_factory=list)
    criteria: dict = Field(default_factory=dict)


class DatasetVersionReq(BaseModel):
    cases: list[TestCaseIn]
    provenance: dict = Field(default_factory=dict)


class EvalRunReq(BaseModel):
    dataset_version_id: Optional[str] = None
    execution_ids: list[str] = Field(default_factory=list)
    evaluators: list[dict]


class ReplayReq(BaseModel):
    execution_id: str
    mode: str = "recorded"
    config: dict = Field(default_factory=dict)
    approved: bool = False


class CompareReq(BaseModel):
    baseline_execution_id: str
    candidate_execution_id: str


class GateReq(BaseModel):
    config: dict
    baseline_run_id: Optional[str] = None
    candidate_run_id: Optional[str] = None


class RetentionReq(BaseModel):
    dry_run: bool = False


class ReviewReq(BaseModel):
    verdict: str  # pass | fail | uncertain
    note: str = ""


class RegisterReq(BaseModel):
    email: str
    password: str
    org_name: str = "My Organization"
    project_name: str = "my-agent-project"
    environment: str = "dev"


class LoginReq(BaseModel):
    email: str
    password: str


class WebhookReq(BaseModel):
    url: str
    secret: Optional[str] = None
    events: list = Field(default_factory=list)


class QuotaReq(BaseModel):
    monthly_quota: Optional[int] = None


class ScheduleReq(BaseModel):
    name: str
    dataset_version_id: Optional[str] = None
    execution_ids: list = Field(default_factory=list)
    evaluators: list = Field(default_factory=list)
    enabled: bool = True


class OidcCallbackReq(BaseModel):
    code: str
    redirect_uri: Optional[str] = None
    state: Optional[str] = None


class SessionReq(BaseModel):
    api_key: str


class ForgotReq(BaseModel):
    email: str


class ResetReq(BaseModel):
    token: str
    new_password: str


def create_app(engine=None) -> FastAPI:
    settings = get_settings()
    import os as _os
    if settings.env == "production" and _os.environ.get("LOOP_ALLOW_PRIVATE_DESTINATIONS", "").lower() in ("1", "true", "yes"):
        raise RuntimeError(
            "production mode refuses LOOP_ALLOW_PRIVATE_DESTINATIONS=true; "
            "use LOOP_ALLOWED_PRIVATE_HOSTS for narrow internal destinations")
    if engine is None:
        from .db import engine as default_engine
        engine = default_engine
    Base.metadata.create_all(bind=engine)
    app = FastAPI(title="Loop", version=__version__)
    app.state.engine = engine
    app.state.storage = make_storage(settings)
    app.state.judge_transport = None  # injectable in tests; None = real HTTP
    app.state.webhook_transport = None  # injectable in tests; None = real HTTP
    app.state.oidc_transport = None  # injectable in tests; None = real HTTP
    # OIDC state lives in the shared DB (oidc_states table) — never process
    # memory — so callbacks work across instances and cannot be replayed.
    if (settings.oidc_issuer or settings.oidc_client_id) and settings.database_url.startswith("sqlite"):
        log.error("OIDC configured with SQLite: state is shared via the DB file, "
                  "but multi-instance production requires PostgreSQL (LOOP_OIDC_* + DATABASE_URL=postgresql+psycopg://…)")

    def db_dep():
        db = SessionLocal(bind=engine) if False else None
        from sqlalchemy.orm import sessionmaker
        s = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
        try:
            yield s
        finally:
            s.close()

    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    cap = settings.max_payload_bytes * 4

    class _BodyLimit:
        """ASGI middleware enforcing a hard request-body cap (413) regardless
        of Content-Length headers / chunked transfer encoding."""

        def __init__(self, asgi_app):
            self.asgi_app = asgi_app

        async def __call__(self, scope, receive, send):
            await self._run(scope, receive, send)

        async def _run(self, scope, receive, send):
            if scope.get("type") != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
                await self.asgi_app(scope, receive, send)
                return
            body_bytes, total = b"", 0
            while True:
                msg = await receive()
                if msg.get("type") != "http.request":
                    break
                chunk = msg.get("body") or b""
                total += len(chunk)
                if total > cap:
                    resp = JSONResponse(status_code=413, content={"error": {"code": "payload_too_large", "message": "request body too large"}})
                    await resp(scope, receive, send)
                    return
                body_bytes += chunk
                if not msg.get("more_body"):
                    break

            async def replay_receive():
                return {"type": "http.request", "body": body_bytes, "more_body": False}

            await self.asgi_app(scope, replay_receive, send)

    app.add_middleware(_BodyLimit)

    class _SecurityHeaders:
        def __init__(self, asgi_app):
            self.asgi_app = asgi_app

        async def __call__(self, scope, receive, send):
            if scope.get("type") != "http":
                await self.asgi_app(scope, receive, send)
                return

            async def send_with_headers(message):
                if message.get("type") == "http.response.start":
                    headers = dict(message.get("headers") or [])
                    def _has(name: bytes) -> bool:
                        return name in headers
                    extra = [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                    ]
                    for k, v in extra:
                        if not _has(k):
                            headers[k] = v
                    message = {**message, "headers": list(headers.items())}
                await send(message)

            await self.asgi_app(scope, receive, send_with_headers)

    app.add_middleware(_SecurityHeaders)

    @app.exception_handler(HTTPException)
    async def http_exc(request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"error": {"code": "error", "message": str(exc.detail)}}
        detail.setdefault("request_id", str(uuid.uuid4()))
        return JSONResponse(status_code=exc.status_code, content=detail)

    # ---------- health ----------
    @app.get("/health")
    def health():
        return {"status": "ok", "service": "loop", "version": __version__}

    @app.get("/metrics")
    def metrics(request: Request, db: Session = Depends(db_dep)):
        """Prometheus-compatible metrics (aggregate counts only, no payloads).

        Protected: requires a valid API key/session OR the dedicated
        LOOP_METRICS_TOKEN bearer (for scrapers). Unauthenticated -> 401."""
        auth = request.headers.get("authorization") or ""
        raw = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if settings.metrics_token and raw and hmac.compare_digest(raw, settings.metrics_token):
            pass  # scraper token accepted
        else:
            resolve_actor(raw or request.headers.get("x-api-key"), db)  # raises 401 if invalid/missing
        import time as _time
        lines = ["# HELP loop_uptime_seconds Process uptime in seconds",
                 "# TYPE loop_uptime_seconds gauge",
                 f"loop_uptime_seconds {int(_time.time() - _started_at)}",
                 "# HELP loop_executions_total Recorded executions by status",
                 "# TYPE loop_executions_total gauge"]
        from sqlalchemy import func as _func
        for status, count in db.query(models.Execution.status, _func.count(models.Execution.id)).group_by(models.Execution.status).all():
            lines.append(f'loop_executions_total{{status="{status}"}} {count}')
        lines += ["# HELP loop_events_total Recorded events", "# TYPE loop_events_total gauge",
                  f"loop_events_total {db.query(_func.count(models.Event.id)).scalar() or 0}"]
        passed = db.query(_func.count(models.EvaluationResult.id)).filter_by(passed=True).scalar() or 0
        failed = db.query(_func.count(models.EvaluationResult.id)).filter_by(passed=False).scalar() or 0
        lines += ["# HELP loop_evaluation_results_total Results by verdict",
                  "# TYPE loop_evaluation_results_total gauge",
                  f'loop_evaluation_results_total{{verdict="pass"}} {passed}',
                  f'loop_evaluation_results_total{{verdict="fail"}} {failed}']
        return JSONResponse(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    @app.get("/ready")
    def ready(db: Session = Depends(db_dep)):
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ready", "database": "ok"}
        except Exception as e:
            return JSONResponse(status_code=503, content={"status": "not_ready", "error": str(e)})

    # ---------- bootstrap ----------
    @app.post("/v1/auth/bootstrap", status_code=201)
    def bootstrap(req: BootstrapReq, request: Request, db: Session = Depends(db_dep)):
        token = settings.bootstrap_token
        existing = db.query(models.Organization).count()
        provided = request.headers.get("x-bootstrap-token", "")
        if existing > 0 and (not token or provided != token):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "bootstrap closed (already initialized); supply valid LOOP_BOOTSTRAP_TOKEN"}})
        if existing == 0 and token and provided != token:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "invalid bootstrap token"}})
        org = models.Organization(name=req.org_name)
        db.add(org); db.flush()
        user = models.User(org_id=org.id, email=req.email)
        db.add(user); db.flush()
        proj = models.Project(org_id=org.id, name=req.project_name)
        db.add(proj); db.flush()
        db.add(models.ProjectMember(project_id=proj.id, user_id=user.id, role="owner"))
        db.add(models.Environment(project_id=proj.id, name=req.environment))
        raw, h, prefix = mint_key()
        cred = models.ApiCredential(project_id=proj.id, user_id=user.id, name="bootstrap-owner", key_hash=h, prefix=prefix, role="owner")
        db.add(cred)
        db.add(models.AuditLog(project_id=proj.id, actor_user_id=user.id, action="bootstrap", target=proj.id, details={}))
        db.commit()
        return {"organization": {"id": org.id, "name": org.name}, "user": {"id": user.id, "email": user.email},
                "project": {"id": proj.id, "name": proj.name}, "environment": req.environment,
                "api_key": raw, "api_key_note": "Shown once. Store it securely; only its hash is persisted."}

    # ---------- dashboard sessions (exchange long-lived key -> short-lived session) ----------
    @app.post("/v1/auth/session")
    def create_session(req: SessionReq, db: Session = Depends(db_dep)):
        check_rate(f"session:{hash_key(req.api_key)[:12]}", 10, db=db, backend=settings.rate_limit_backend)
        # Only a long-lived lp_ API key may mint a session. An ls_ session
        # token must never be exchangeable for a fresh session — otherwise
        # revoking one session would leave its forked sessions alive.
        if req.api_key.startswith("ls_"):
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "session tokens cannot create new sessions; present a long-lived API key"}})
        actor = resolve_actor(req.api_key, db)  # validates lp_ key
        raw, h = mint_session_token()
        expires = datetime.now(timezone.utc) + timedelta(hours=8)
        row = models.SessionToken(token_hash=h, project_id=actor.project_id, user_id=actor.user_id,
                                  role=actor.role, expires_at=expires)
        db.add(row); db.commit()
        return {"session_token": raw, "expires_at": expires.isoformat(), "project_id": actor.project_id, "role": actor.role}

    @app.delete("/v1/auth/session")
    def revoke_session(request: Request, db: Session = Depends(db_dep)):
        auth = request.headers.get("authorization") or ""
        raw = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if raw.startswith("ls_"):
            row = db.query(models.SessionToken).filter_by(token_hash=hash_key(raw)).first()
            if row:
                row.revoked_at = datetime.now(timezone.utc)
                db.commit()
        return {"revoked": True}

    # ---------- accounts: register / login ----------
    @app.post("/v1/auth/register", status_code=201)
    def register(req: RegisterReq, db: Session = Depends(db_dep)):
        check_rate(f"register:{req.email.lower()}", 10, db=db, backend=settings.rate_limit_backend)
        if not settings.allow_registration:
            raise HTTPException(403, detail={"error": {"code": "registration_disabled", "message": "registration is disabled (set LOOP_ALLOW_REGISTRATION=true to enable)"}})
        if len(req.password) < 8 or "@" not in req.email:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "password must be >=8 chars and email must be valid"}})
        if db.query(models.User).filter_by(email=req.email).first():
            raise HTTPException(409, detail={"error": {"code": "conflict", "message": "an account with this email already exists"}})
        org = models.Organization(name=req.org_name); db.add(org); db.flush()
        user = models.User(org_id=org.id, email=req.email, password_hash=hash_password(req.password)); db.add(user); db.flush()
        proj = models.Project(org_id=org.id, name=req.project_name); db.add(proj); db.flush()
        db.add(models.ProjectMember(project_id=proj.id, user_id=user.id, role="owner"))
        db.add(models.Environment(project_id=proj.id, name=req.environment))
        raw, h, prefix = mint_key()
        cred = models.ApiCredential(project_id=proj.id, user_id=user.id, name="owner-key", key_hash=h, prefix=prefix, role="owner")
        db.add(cred)
        db.add(models.AuditLog(project_id=proj.id, actor_user_id=user.id, action="auth.register", target=user.id, details={"email": req.email}))
        db.commit()
        return {"organization": {"id": org.id, "name": org.name}, "user": {"id": user.id, "email": user.email},
                "project": {"id": proj.id, "name": proj.name}, "api_key": raw,
                "note": "Shown once; only its hash is persisted. Use it as Bearer token."}

    @app.post("/v1/auth/login")
    def login(req: LoginReq, db: Session = Depends(db_dep)):
        check_rate(f"login:{req.email.lower()}", 10, db=db, backend=settings.rate_limit_backend)
        user = db.query(models.User).filter_by(email=req.email).first()
        if not user or not verify_password(req.password, user.password_hash):
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "invalid email or password"}})
        memberships = db.query(models.ProjectMember).filter_by(user_id=user.id).order_by(models.ProjectMember.id).all()
        if not memberships:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "user has no project membership"}})
        projects_out = []
        for m in memberships[:20]:
            raw, h, prefix = mint_key()
            db.add(models.ApiCredential(project_id=m.project_id, user_id=user.id, name=f"login:{user.email}",
                                        key_hash=h, prefix=prefix, role=m.role,
                                        expires_at=datetime.now(timezone.utc) + timedelta(days=30)))
            proj = db.query(models.Project).filter_by(id=m.project_id).first()
            projects_out.append({"project_id": m.project_id, "name": proj.name if proj else m.project_id,
                                 "api_key": raw, "role": m.role})
        db.add(models.AuditLog(project_id=memberships[0].project_id, actor_user_id=user.id, action="auth.login", target=user.id, details={"projects": len(projects_out)}))
        db.commit()
        first = projects_out[0]
        return {"api_key": first["api_key"], "project_id": first["project_id"], "role": first["role"],
                "user": {"id": user.id, "email": user.email}, "expires_in_days": 30, "projects": projects_out}

    # ---------- OIDC SSO (DB-backed one-time state + PKCE + nonce) ----------
    @app.get("/v1/auth/oidc/authorize-url")
    def oidc_authorize(redirect_uri: Optional[str] = None, db: Session = Depends(db_dep)):
        import base64, hashlib as _hl, secrets as _secrets, urllib.parse as _up
        if not settings.oidc_issuer or not settings.oidc_client_id:
            raise HTTPException(503, detail={"error": {"code": "oidc_not_configured", "message": "OIDC is not configured (set LOOP_OIDC_ISSUER and LOOP_OIDC_CLIENT_ID)"}})
        uri = redirect_uri or settings.oidc_redirect_uri
        if not uri:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "redirect_uri required"}})
        now = datetime.now(timezone.utc)
        try:
            db.query(models.OidcState).filter(models.OidcState.expires_at < now).delete(synchronize_session=False)
            state = _secrets.token_urlsafe(32)
            nonce = _secrets.token_urlsafe(16)
            verifier = _secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(_hl.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            db.add(models.OidcState(state_hash=hash_key(state), nonce=nonce, code_verifier=verifier,
                                    redirect_uri=uri, issuer=settings.oidc_issuer,
                                    expires_at=now + timedelta(minutes=10)))
            db.commit()
        except Exception:
            db.rollback()
            raise HTTPException(503, detail={"error": {"code": "oidc_state_unavailable", "message": "OIDC state store unavailable (fail-closed)"}})
        qs = _up.urlencode({"client_id": settings.oidc_client_id, "redirect_uri": uri,
                            "response_type": "code", "scope": "openid email profile", "state": state,
                            "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"})
        return {"authorize_url": f"{settings.oidc_issuer.rstrip('/')}/authorize?{qs}", "state": state, "nonce": nonce}

    @app.post("/v1/auth/oidc/callback")
    def oidc_callback(req: OidcCallbackReq, db: Session = Depends(db_dep)):
        import base64, httpx as _httpx, json as _json
        if not settings.oidc_issuer or not settings.oidc_client_id:
            raise HTTPException(503, detail={"error": {"code": "oidc_not_configured", "message": "OIDC is not configured"}})
        if not req.state:
            raise HTTPException(400, detail={"error": {"code": "invalid_state", "message": "state required"}})
        now = datetime.now(timezone.utc)
        try:
            row = db.query(models.OidcState).filter_by(state_hash=hash_key(req.state)).first()
            if not row or row.consumed_at is not None:
                raise HTTPException(400, detail={"error": {"code": "invalid_state", "message": "state mismatch, expired, or already used"}})
            exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
            if exp < now or row.issuer != settings.oidc_issuer:
                raise HTTPException(400, detail={"error": {"code": "invalid_state", "message": "state expired or issuer mismatch"}})
            if req.redirect_uri and req.redirect_uri != row.redirect_uri:
                raise HTTPException(400, detail={"error": {"code": "invalid_state", "message": "redirect_uri mismatch"}})
            # Atomic single-use consumption (concurrent callbacks: exactly one wins)
            upd = db.execute(update(models.OidcState)
                             .where(models.OidcState.id == row.id, models.OidcState.consumed_at.is_(None))
                             .values(consumed_at=now).execution_options(synchronize_session=False))
            db.commit()
            if upd.rowcount != 1:
                raise HTTPException(400, detail={"error": {"code": "invalid_state", "message": "state already used"}})
            expected_nonce, verifier, redirect_uri = row.nonce, row.code_verifier, row.redirect_uri
        except HTTPException:
            raise
        except Exception:
            db.rollback()
            raise HTTPException(503, detail={"error": {"code": "oidc_state_unavailable", "message": "OIDC state store unavailable (fail-closed)"}})
        issuer = settings.oidc_issuer.rstrip("/")
        transport = getattr(app.state, "oidc_transport", None)
        try:
            with _httpx.Client(timeout=30, transport=transport, trust_env=False) as c:
                tok = c.post(f"{issuer}/token", data={
                    "grant_type": "authorization_code", "code": req.code,
                    "redirect_uri": redirect_uri, "code_verifier": verifier,
                    "client_id": settings.oidc_client_id, "client_secret": settings.oidc_client_secret})
                tok.raise_for_status()
                tok_json = tok.json()
                access = tok_json["access_token"]
                id_token = tok_json.get("id_token")
                if id_token:
                    try:
                        payload_seg = id_token.split(".")[1]
                        claims = _json.loads(base64.urlsafe_b64decode(payload_seg + "=" * (-len(payload_seg) % 4)))
                        if claims.get("nonce") is not None and claims["nonce"] != expected_nonce:
                            raise HTTPException(400, detail={"error": {"code": "invalid_nonce", "message": "nonce mismatch"}})
                        if claims.get("iss") not in (None, settings.oidc_issuer.rstrip("/")):
                            raise HTTPException(400, detail={"error": {"code": "invalid_issuer", "message": "issuer mismatch"}})
                    except HTTPException:
                        raise
                    except Exception:
                        raise HTTPException(400, detail={"error": {"code": "invalid_id_token", "message": "malformed id_token"}})
                ui = c.get(f"{issuer}/userinfo", headers={"Authorization": f"Bearer {access}"})
                ui.raise_for_status()
                info = ui.json()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(502, detail={"error": {"code": "oidc_exchange_failed", "message": str(e)[:200]}})
        sub, email = info.get("sub"), info.get("email") or f"{sub}@sso.local"
        user = (db.query(models.User).filter_by(oidc_sub=sub).first() if sub else None) \
            or db.query(models.User).filter_by(email=email).first()
        if not user:
            org = models.Organization(name=f"{email.split('@')[-1]} Organization"); db.add(org); db.flush()
            user = models.User(org_id=org.id, email=email, oidc_sub=sub); db.add(user); db.flush()
        elif sub and not user.oidc_sub:
            user.oidc_sub = sub
        memberships = db.query(models.ProjectMember).filter_by(user_id=user.id).all()
        if not memberships:
            proj = models.Project(org_id=user.org_id, name="sso-project"); db.add(proj); db.flush()
            db.add(models.ProjectMember(project_id=proj.id, user_id=user.id, role="owner"))
            db.add(models.Environment(project_id=proj.id, name="dev"))
            db.flush()
            memberships = db.query(models.ProjectMember).filter_by(user_id=user.id).all()
        projects_out = []
        for m in memberships[:20]:
            raw, h, prefix = mint_key()
            db.add(models.ApiCredential(project_id=m.project_id, user_id=user.id, name=f"sso:{email}",
                                        key_hash=h, prefix=prefix, role=m.role,
                                        expires_at=datetime.now(timezone.utc) + timedelta(days=30)))
            proj = db.query(models.Project).filter_by(id=m.project_id).first()
            projects_out.append({"project_id": m.project_id, "name": proj.name if proj else m.project_id,
                                 "api_key": raw, "role": m.role})
        db.add(models.AuditLog(project_id=memberships[0].project_id, actor_user_id=user.id, action="auth.oidc_login", target=user.id, details={"sub": sub}))
        db.commit()
        first = projects_out[0]
        return {"api_key": first["api_key"], "project_id": first["project_id"], "role": first["role"],
                "user": {"id": user.id, "email": email}, "projects": projects_out}

    # ---------- password reset ----------
    def _send_reset_email(to: str, token: str) -> bool:
        if not settings.smtp_host:
            return False
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = "Reset your Loop password"
        msg["From"] = settings.smtp_from
        msg["To"] = to
        msg.set_content(f"Reset your Loop password within 1 hour using this code:\n\n{token}\n\nIf you did not request this, ignore this email.\n")
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
                if settings.smtp_username:
                    s.starttls()
                    s.login(settings.smtp_username, settings.smtp_password)
                s.send_message(msg)
            return True
        except Exception as e:
            log.warning("reset email failed: %s", e)
            return False

    @app.post("/v1/auth/forgot-password")
    def forgot_password(req: ForgotReq, db: Session = Depends(db_dep)):
        check_rate(f"forgot:{req.email.lower()}", 5, db=db, backend=settings.rate_limit_backend)
        user = db.query(models.User).filter_by(email=req.email).first()
        out = {"sent": True, "message": "If an account exists for this email, a reset code is on its way."}
        if user and user.password_hash:
            import secrets as _secrets
            raw = _secrets.token_urlsafe(32)
            db.add(models.PasswordResetToken(user_id=user.id, token_hash=hash_key(raw),
                                             expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
            db.commit()
            if settings.expose_reset_token:
                out["reset_token"] = raw  # dev/self-hosted without SMTP only
                out["message"] = "Reset code generated (dev mode: shown here because email is not configured)."
            elif not _send_reset_email(user.email, raw):
                log.warning("password reset requested for %s but SMTP is not configured; set LOOP_SMTP_* or LOOP_EXPOSE_RESET_TOKEN=true", user.email)
        return out

    @app.post("/v1/auth/reset-password")
    def reset_password(req: ResetReq, db: Session = Depends(db_dep)):
        if len(req.new_password) < 8:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "new_password must be >= 8 chars"}})
        tok = db.query(models.PasswordResetToken).filter_by(token_hash=hash_key(req.token)).first()
        if not tok or tok.used_at is not None:
            raise HTTPException(400, detail={"error": {"code": "invalid_token", "message": "reset code is invalid or already used"}})
        exp = tok.expires_at if tok.expires_at.tzinfo else tok.expires_at.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(400, detail={"error": {"code": "invalid_token", "message": "reset code expired — request a new one"}})
        user = db.query(models.User).filter_by(id=tok.user_id).first()
        if not user:
            raise HTTPException(400, detail={"error": {"code": "invalid_token", "message": "reset code is invalid"}})
        user.password_hash = hash_password(req.new_password)
        tok.used_at = datetime.now(timezone.utc)
        mship = db.query(models.ProjectMember).filter_by(user_id=user.id).first()
        if mship:
            db.add(models.AuditLog(project_id=mship.project_id, actor_user_id=user.id, action="auth.password_reset", target=user.id, details={}))
        db.commit()
        return {"reset": True}

    # ---------- organizations ----------
    @app.get("/v1/organizations/{org_id}/projects")
    def list_org_projects(org_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        base = db.query(models.Project).filter_by(id=cred.project_id).first()
        if not base or base.org_id != org_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key's organization does not match"}})
        out = []
        for p in db.query(models.Project).filter_by(org_id=org_id).all():
            out.append({"id": p.id, "name": p.name, "capture_policy": p.capture_policy,
                        "execution_count": db.query(models.Execution).filter_by(project_id=p.id).count()})
        return {"organization_id": org_id, "projects": out}

    # ---------- projects ----------
    @app.post("/v1/projects", status_code=201)
    def create_project(req: ProjectReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "creating projects requires owner/admin key"}})
        if req.capture_policy not in ("full", "redacted", "metadata_only"):
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "capture_policy must be full|redacted|metadata_only"}})
        base = db.query(models.Project).filter_by(id=cred.project_id).first()
        proj = models.Project(org_id=base.org_id, name=req.name, capture_policy=req.capture_policy, retention_days=req.retention_days)
        db.add(proj); db.flush()
        db.add(models.Environment(project_id=proj.id, name="dev"))
        db.add(models.AuditLog(project_id=proj.id, actor_user_id=cred.user_id, action="project.create", target=proj.id, details={"name": req.name}))
        db.commit()
        return {"id": proj.id, "name": proj.name, "capture_policy": proj.capture_policy, "retention_days": proj.retention_days,
                "note": "Create a project-scoped key for this project via POST /v1/projects/{id}/api-keys using an owner key of your org."}

    @app.get("/v1/projects")
    def list_projects(cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        proj = db.query(models.Project).filter_by(id=cred.project_id).first()
        return {"projects": [{"id": proj.id, "name": proj.name, "capture_policy": proj.capture_policy, "retention_days": proj.retention_days}] if proj else []}

    @app.get("/v1/projects/{project_id}")
    def get_project(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        p = get_project_or_404(db, project_id)
        return {"id": p.id, "name": p.name, "capture_policy": p.capture_policy, "retention_days": p.retention_days, "org_id": p.org_id}

    @app.delete("/v1/projects/{project_id}")
    def delete_project(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role != "owner":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "deleting a project requires its owner key"}})
        p = get_project_or_404(db, project_id)
        exec_ids = [eid for (eid,) in db.query(models.Execution.id).filter_by(project_id=project_id).all()]
        ds_ids = [d for (d,) in db.query(models.Dataset.id).filter_by(project_id=project_id).all()]
        dv_ids = [v for (v,) in db.query(models.DatasetVersion.id).filter(models.DatasetVersion.dataset_id.in_(ds_ids)).all()] if ds_ids else []
        run_ids = [r for (r,) in db.query(models.EvaluationRun.id).filter_by(project_id=project_id).all()]
        blob_refs: list = []
        for r in db.query(models.Execution).filter_by(project_id=project_id).all():
            for field in (r.output, r.input_data, r.error):
                _collect_refs(field, blob_refs)
        if exec_ids:
            for (payload,) in db.query(models.Event.payload).filter(models.Event.execution_id.in_(exec_ids)).all():
                _collect_refs(payload, blob_refs)
        counts = {}

        def _del(label, query):
            counts[label] = query.delete(synchronize_session=False)

        if exec_ids:
            _del("events", db.query(models.Event).filter(models.Event.execution_id.in_(exec_ids)))
            _del("spans", db.query(models.Span).filter(models.Span.execution_id.in_(exec_ids)))
        if run_ids:
            _del("evaluation_results", db.query(models.EvaluationResult).filter(models.EvaluationResult.run_id.in_(run_ids)))
        if dv_ids:
            _del("test_cases", db.query(models.TestCase).filter(models.TestCase.dataset_version_id.in_(dv_ids)))
            _del("dataset_versions", db.query(models.DatasetVersion).filter(models.DatasetVersion.id.in_(dv_ids)))
        _del("evaluation_schedules", db.query(models.EvaluationSchedule).filter_by(project_id=project_id))
        _del("evaluation_runs", db.query(models.EvaluationRun).filter_by(project_id=project_id))
        _del("replay_runs", db.query(models.ReplayRun).filter_by(project_id=project_id))
        _del("comparisons", db.query(models.Comparison).filter_by(project_id=project_id))
        _del("quarantine", db.query(models.Quarantine).filter_by(project_id=project_id))
        _del("executions", db.query(models.Execution).filter_by(project_id=project_id))
        _del("datasets", db.query(models.Dataset).filter_by(project_id=project_id))
        _del("api_credentials", db.query(models.ApiCredential).filter_by(project_id=project_id))
        _del("project_members", db.query(models.ProjectMember).filter_by(project_id=project_id))
        _del("environments", db.query(models.Environment).filter_by(project_id=project_id))
        _del("agents", db.query(models.Agent).filter_by(project_id=project_id))
        _del("audit_logs", db.query(models.AuditLog).filter_by(project_id=project_id))
        db.delete(p)
        db.commit()
        counts["blobs_deleted"] = _delete_refs(app.state.storage, blob_refs)
        return {"deleted": True, "project_id": project_id, "counts": counts}

    # ---------- environments & agents ----------
    @app.post("/v1/projects/{project_id}/environments", status_code=201)
    def create_env(project_id: str, req: NamedReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role for this project"}})
        env = db.query(models.Environment).filter_by(project_id=project_id, name=req.name).first()
        if not env:
            env = models.Environment(project_id=project_id, name=req.name); db.add(env); db.commit()
        return {"id": env.id, "name": env.name, "project_id": project_id}

    @app.get("/v1/projects/{project_id}/environments")
    def list_envs(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        return {"environments": [{"id": e.id, "name": e.name} for e in db.query(models.Environment).filter_by(project_id=project_id).all()]}

    @app.post("/v1/projects/{project_id}/agents", status_code=201)
    def create_agent(project_id: str, req: NamedReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role for this project"}})
        ver = req.version or "1"
        ag = db.query(models.Agent).filter_by(project_id=project_id, name=req.name, version=ver).first()
        if not ag:
            ag = models.Agent(project_id=project_id, name=req.name, version=ver); db.add(ag); db.commit()
        return {"id": ag.id, "name": ag.name, "version": ag.version, "project_id": project_id}

    @app.get("/v1/projects/{project_id}/agents")
    def list_agents(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        return {"agents": [{"id": a.id, "name": a.name, "version": a.version} for a in db.query(models.Agent).filter_by(project_id=project_id).all()]}

    # ---------- API keys ----------
    @app.post("/v1/projects/{project_id}/api-keys", status_code=201)
    def create_key(project_id: str, req: ApiKeyReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "requires owner/admin key for this project"}})
        if req.role not in ("viewer", "member", "admin", "owner"):
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "invalid role"}})
        raw, h, prefix = mint_key()
        exp = datetime.now(timezone.utc) + timedelta(days=req.expires_days) if req.expires_days else None
        k = models.ApiCredential(project_id=project_id, user_id=cred.user_id, name=req.name, key_hash=h, prefix=prefix, role=req.role, expires_at=exp)
        db.add(k); audit(db, project_id, cred, "api_key.create", k.id, {"name": req.name, "role": req.role}); db.commit()
        return {"id": k.id, "name": k.name, "role": k.role, "prefix": k.prefix, "api_key": raw, "note": "Shown once; only hash persisted."}

    @app.get("/v1/projects/{project_id}/api-keys")
    def list_keys(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "requires owner/admin"}})
        return {"api_keys": [{"id": k.id, "name": k.name, "prefix": k.prefix, "role": k.role, "revoked": k.revoked_at is not None,
                              "expires_at": k.expires_at.isoformat() if k.expires_at else None} for k in db.query(models.ApiCredential).filter_by(project_id=project_id).all()]}

    @app.delete("/v1/projects/{project_id}/api-keys/{key_id}")
    def revoke_key(project_id: str, key_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "requires owner/admin"}})
        k = db.query(models.ApiCredential).filter_by(id=key_id, project_id=project_id).first()
        if not k:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "key not found"}})
        k.revoked_at = datetime.now(timezone.utc)
        audit(db, project_id, cred, "api_key.revoke", key_id, {}); db.commit()
        return {"revoked": True, "id": key_id}

    # ---------- ingestion ----------
    @app.post("/v1/projects/{project_id}/executions/ingest")
    def ingest(project_id: str, req: IngestReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "ingestion requires member+ key for this project"}})
        if len(req.events) > settings.max_batch_events:
            raise HTTPException(413, detail={"error": {"code": "batch_too_large", "message": f"max {settings.max_batch_events} events per batch"}})
        proj = get_project_or_404(db, project_id)
        meta = req.execution or {}
        external_id = meta.get("external_id") or meta.get("id")
        if not external_id:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "execution.external_id required"}})
        execution = db.query(models.Execution).filter_by(project_id=project_id, external_id=str(external_id)).first()
        if not execution and proj.monthly_quota:
            month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            used = db.query(models.Execution).filter(models.Execution.project_id == project_id,
                                                     models.Execution.created_at >= month_start).count()
            if used >= int(proj.monthly_quota):
                raise HTTPException(429, detail={"error": {"code": "quota_exceeded",
                    "message": f"monthly execution quota ({proj.monthly_quota}) reached for this project"}})
        if not execution:
            execution = models.Execution(project_id=project_id, external_id=str(external_id),
                                         agent_name=meta.get("agent_name"), agent_version=meta.get("agent_version"),
                                         model=meta.get("model"), environment_name=meta.get("environment_name", "dev"),
                                         status="running", started_at=datetime.now(timezone.utc))
            try:
                if meta.get("input") is not None and contains_reserved_ref(meta.get("input")):
                    raise HTTPException(422, detail={"error": {"code": "validation", "message": "reserved storage reference field in user payload"}})
                execution.input_data = maybe_offload(redact(meta.get("input"), proj.capture_policy), app.state.storage, settings.offload_threshold_bytes, ns=f"project:{project_id}") if meta.get("input") is not None else None
            except RedactionError as e:
                raise HTTPException(422, detail={"error": {"code": "redaction_failed", "message": str(e)}})
            if execution.input_data is not None:
                execution.input_hash = hashlib.sha256(json.dumps(execution.input_data, sort_keys=True, default=str).encode()).hexdigest()[:16]
            db.add(execution); db.flush()
        accepted, deduplicated, quarantined = 0, 0, []
        total_tokens = 0
        batch_spans: dict[str, models.Span] = {}
        storage = app.state.storage
        threshold = settings.offload_threshold_bytes
        for ev in req.events:
            existing = db.query(models.Event).filter_by(project_id=project_id, client_event_id=ev.client_event_id).first()
            if existing:
                deduplicated += 1; continue
            reason = None
            if ev.schema_version != 1:
                reason = f"unsupported schema_version {ev.schema_version}"
            elif ev.type not in KNOWN_EVENT_TYPES:
                reason = f"unknown event type {ev.type}"
            seq_conflict = db.query(models.Event).filter_by(execution_id=execution.id, sequence_no=ev.sequence_no).first()
            if seq_conflict and not reason:
                reason = f"sequence_no {ev.sequence_no} already used with different client_event_id"
            payload = None
            if not reason:
                redacted = None
                try:
                    redacted = redact(ev.payload, proj.capture_policy)
                except RedactionError as e:
                    reason = f"redaction failed: {e}"
                if not reason and contains_reserved_ref(redacted):
                    reason = "reserved storage reference field in user payload"
                if not reason:
                    payload = maybe_offload(redacted, storage, threshold, ns=f"project:{project_id}")
            if reason:
                db.add(models.Quarantine(project_id=project_id, client_event_id=ev.client_event_id, reason=reason, raw={"type": ev.type, "sequence_no": ev.sequence_no}))
                quarantined.append({"client_event_id": ev.client_event_id, "reason": reason})
                continue
            db.add(models.Event(project_id=project_id, execution_id=execution.id, client_event_id=ev.client_event_id,
                                sequence_no=ev.sequence_no, type=ev.type, span_id=ev.span_id, parent_span_id=ev.parent_span_id,
                                name=ev.name, payload=payload or {}))
            accepted += 1
            logic = resolve(payload, storage, expected_ns=f"project:{project_id}") if payload is not None else {}
            if ev.span_id and ev.type in ("span.start", "span.finish"):
                span = batch_spans.get(ev.span_id) or db.query(models.Span).filter_by(execution_id=execution.id, span_id=ev.span_id).first()
                if not span:
                    span = models.Span(execution_id=execution.id, span_id=ev.span_id, parent_span_id=ev.parent_span_id,
                                       name=ev.name or (payload or {}).get("name"), kind=ev.type)
                    db.add(span); db.flush()
                    batch_spans[ev.span_id] = span
                if ev.type == "span.finish":
                    span.status = (logic or {}).get("status", "finished")
            if ev.type == "model.response":
                usage = (logic or {}).get("usage") or {}
                if isinstance(usage, dict):
                    total_tokens += int(usage.get("total_tokens") or 0)
                    execution.total_tokens = (execution.total_tokens or 0) + int(usage.get("total_tokens") or 0)
                    cost = _event_cost(execution.model, usage, logic)
                    if cost is not None:
                        execution.total_cost_usd = (execution.total_cost_usd or 0.0) + cost
                        execution.cost_estimated = True
            if ev.type == "execution.finish":
                execution.status = (logic or {}).get("status", "finished")
                execution.output = maybe_offload((logic or {}).get("output"), storage, threshold, ns=f"project:{project_id}")
                execution.error = maybe_offload((logic or {}).get("error"), storage, threshold, ns=f"project:{project_id}")
                if (logic or {}).get("duration_ms") is not None:
                    execution.duration_ms = float(logic["duration_ms"])
                execution.finished_at = datetime.now(timezone.utc)
                if (logic or {}).get("agent_version") and not execution.agent_version:
                    execution.agent_version = logic["agent_version"]
            if ev.type == "error":
                execution.error = payload
        db.commit()
        return {"execution_id": execution.id, "external_id": execution.external_id,
                "accepted": accepted, "deduplicated": deduplicated, "quarantined": quarantined,
                "acknowledged_persistence": True}

    @app.get("/v1/projects/{project_id}/executions")
    def list_executions(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep),
                        limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                        status: Optional[str] = None, agent_name: Optional[str] = None,
                        q: Optional[str] = None):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        query = db.query(models.Execution).filter_by(project_id=project_id)
        if status:
            query = query.filter_by(status=status)
        if agent_name:
            query = query.filter_by(agent_name=agent_name)
        if q:
            like = f"%{q}%"
            query = query.filter(or_(models.Execution.external_id.ilike(like),
                                     models.Execution.agent_name.ilike(like),
                                     models.Execution.model.ilike(like)))
        q = query
        total = q.count()
        rows = q.order_by(models.Execution.created_at.desc()).offset(offset).limit(limit).all()
        return {"executions": [execution_to_dict(r, app.state.storage) for r in rows], "total": total, "limit": limit, "offset": offset}

    @app.get("/v1/projects/{project_id}/executions/{execution_id}")
    def get_execution_ep(project_id: str, execution_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        e = get_execution(db, project_id, execution_id)
        spans = db.query(models.Span).filter_by(execution_id=e.id).all()
        d = execution_to_dict(e, app.state.storage)
        d["spans"] = [{"span_id": s.span_id, "parent_span_id": s.parent_span_id, "name": s.name, "kind": s.kind, "status": s.status} for s in spans]
        d["event_count"] = db.query(models.Event).filter_by(execution_id=e.id).count()
        return d

    @app.get("/v1/projects/{project_id}/executions/{execution_id}/events")
    def get_events(project_id: str, execution_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep),
                   since_seq: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        get_execution(db, project_id, execution_id)
        rows = (db.query(models.Event).filter(models.Event.execution_id == execution_id, models.Event.sequence_no >= since_seq)
                .order_by(models.Event.sequence_no).limit(limit).all())
        evs = []
        for r in rows:
            d = event_to_dict(r)
            d["payload"] = resolve(d["payload"], app.state.storage, expected_ns=f"project:{project_id}")
            evs.append(d)
        return {"events": evs, "count": len(rows)}

    @app.post("/v1/projects/{project_id}/executions/{execution_id}/promote", status_code=201)
    def promote_execution(project_id: str, execution_id: str, body: Optional[dict] = None,
                          cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        """Turn a captured execution into a versioned dataset test case (one click).

        Creates the dataset if needed and appends the case as a NEW dataset
        version (previous versions untouched). Expected output/required tool
        are taken from the recorded execution itself.
        """
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        body = body or {}
        ex = get_execution(db, project_id, execution_id)
        ds_name = body.get("dataset_name") or "promoted-cases"
        ds = db.query(models.Dataset).filter_by(project_id=project_id, name=ds_name).first()
        if ds and ds.deleted_at:
            raise HTTPException(409, detail={"error": {"code": "conflict", "message": "dataset name was deleted; choose another"}})
        if not ds:
            ds = models.Dataset(project_id=project_id, name=ds_name); db.add(ds); db.flush()
        case_key = body.get("case_key") or ex.external_id or execution_id
        latest = db.query(models.DatasetVersion).filter_by(dataset_id=ds.id).order_by(models.DatasetVersion.version_no.desc()).first()
        prev_cases = []
        if latest:
            existing = db.query(models.TestCase).filter_by(dataset_version_id=latest.id).all()
            if any(c.case_key == case_key for c in existing):
                raise HTTPException(409, detail={"error": {"code": "conflict", "message": f"case {case_key} already exists in latest version"}})
            prev_cases = [{"case_key": c.case_key, "input": c.input, "context": c.context,
                           "expected": c.expected, "tags": c.tags, "criteria": c.criteria} for c in existing]
        evs = events_for(db, ex.id, app.state.storage)
        first_tool = next(((e.get("payload") or {}).get("tool_name") for e in evs if e.get("type") == "tool.request"), None)
        expected = {"output": execution_to_dict(ex, app.state.storage)["output"]}
        if first_tool:
            expected["required_tool"] = first_tool
        new_case = {"case_key": case_key,
                    "input": {"execution_external_id": ex.external_id, "prompt": (ex.input_data or {}) if isinstance(ex.input_data, dict) else {}},
                    "context": {"promoted_from_execution": ex.id, "agent": ex.agent_name, "model": ex.model},
                    "expected": expected, "tags": ["promoted"], "criteria": {}}
        v = models.DatasetVersion(dataset_id=ds.id, version_no=(latest.version_no + 1 if latest else 1),
                                  provenance={"source": "promote-execution", "execution_id": ex.id})
        db.add(v); db.flush()
        for c in prev_cases + [new_case]:
            db.add(models.TestCase(dataset_version_id=v.id, **c))
        audit(db, project_id, cred, "execution.promote", ex.id, {"dataset": ds_name, "case_key": case_key, "version": v.version_no})
        db.commit()
        return {"dataset_id": ds.id, "dataset_name": ds_name, "dataset_version_id": v.id,
                "version_no": v.version_no, "case_key": case_key, "created": True}

    # ---------- datasets ----------
    @app.post("/v1/projects/{project_id}/datasets", status_code=201)
    def create_dataset(project_id: str, req: DatasetReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        ds = db.query(models.Dataset).filter_by(project_id=project_id, name=req.name).first()
        if ds and ds.deleted_at:
            raise HTTPException(409, detail={"error": {"code": "conflict", "message": "dataset name was deleted; choose a new name"}})
        if not ds:
            ds = models.Dataset(project_id=project_id, name=req.name); db.add(ds); db.commit()
        return {"id": ds.id, "name": ds.name, "project_id": project_id}

    @app.get("/v1/projects/{project_id}/datasets")
    def list_datasets(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        out = []
        for ds in db.query(models.Dataset).filter(models.Dataset.project_id == project_id, models.Dataset.deleted_at.is_(None)).all():
            vers = db.query(models.DatasetVersion).filter_by(dataset_id=ds.id).order_by(models.DatasetVersion.version_no.desc()).all()
            out.append({"id": ds.id, "name": ds.name, "versions": [{"id": v.id, "version_no": v.version_no, "case_count": db.query(models.TestCase).filter_by(dataset_version_id=v.id).count()} for v in vers]})
        return {"datasets": out}

    @app.post("/v1/projects/{project_id}/datasets/{dataset_id}/versions", status_code=201)
    def create_dataset_version(project_id: str, dataset_id: str, req: DatasetVersionReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        ds = db.query(models.Dataset).filter_by(id=dataset_id, project_id=project_id).first()
        if not ds or ds.deleted_at:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "dataset not found"}})
        if len(req.cases) > 10000:
            raise HTTPException(413, detail={"error": {"code": "too_large", "message": "max 10000 cases per version"}})
        prev = db.query(models.DatasetVersion).filter_by(dataset_id=dataset_id).order_by(models.DatasetVersion.version_no.desc()).first()
        v = models.DatasetVersion(dataset_id=dataset_id, version_no=(prev.version_no + 1 if prev else 1), provenance=req.provenance)
        db.add(v); db.flush()
        seen = set()
        for c in req.cases:
            if c.case_key in seen:
                raise HTTPException(422, detail={"error": {"code": "validation", "message": f"duplicate case_key {c.case_key}"}})
            seen.add(c.case_key)
            db.add(models.TestCase(dataset_version_id=v.id, case_key=c.case_key, input=c.input, context=c.context, expected=c.expected, tags=c.tags, criteria=c.criteria))
        db.commit()
        return {"id": v.id, "dataset_id": dataset_id, "version_no": v.version_no, "case_count": len(req.cases)}

    @app.get("/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version_id}")
    def get_dataset_version(project_id: str, dataset_id: str, version_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        v = db.query(models.DatasetVersion).filter_by(id=version_id, dataset_id=dataset_id).first()
        if not v:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "dataset version not found"}})
        cases = db.query(models.TestCase).filter_by(dataset_version_id=version_id).all()
        return {"id": v.id, "version_no": v.version_no, "provenance": v.provenance,
                "cases": [{"id": c.id, "case_key": c.case_key, "input": c.input, "context": c.context, "expected": c.expected, "tags": c.tags, "criteria": c.criteria} for c in cases]}

    @app.post("/v1/projects/{project_id}/datasets/{dataset_id}/export")
    def export_dataset(project_id: str, dataset_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        ds = db.query(models.Dataset).filter_by(id=dataset_id, project_id=project_id).first()
        if not ds:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "dataset not found"}})
        v = db.query(models.DatasetVersion).filter_by(dataset_id=dataset_id).order_by(models.DatasetVersion.version_no.desc()).first()
        if not v:
            return {"dataset": ds.name, "version_no": None, "cases": []}
        cases = db.query(models.TestCase).filter_by(dataset_version_id=v.id).all()
        return {"dataset": ds.name, "version_no": v.version_no,
                "cases": [{"case_key": c.case_key, "input": c.input, "context": c.context, "expected": c.expected, "tags": c.tags, "criteria": c.criteria} for c in cases]}

    @app.post("/v1/projects/{project_id}/datasets/{dataset_id}/import", status_code=201)
    def import_dataset(project_id: str, dataset_id: str, req: DatasetVersionReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        """Import cases (e.g. from export) as a NEW dataset version. Existing versions are never mutated."""
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        ds = db.query(models.Dataset).filter_by(id=dataset_id, project_id=project_id).first()
        if not ds or ds.deleted_at:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "dataset not found"}})
        if len(req.cases) > 10000:
            raise HTTPException(413, detail={"error": {"code": "too_large", "message": "max 10000 cases per version"}})
        prev = db.query(models.DatasetVersion).filter_by(dataset_id=dataset_id).order_by(models.DatasetVersion.version_no.desc()).first()
        prov = dict(req.provenance or {})
        prov.setdefault("imported_at", datetime.now(timezone.utc).isoformat())
        v = models.DatasetVersion(dataset_id=dataset_id, version_no=(prev.version_no + 1 if prev else 1), provenance=prov)
        db.add(v); db.flush()
        seen = set()
        for c in req.cases:
            if c.case_key in seen:
                raise HTTPException(422, detail={"error": {"code": "validation", "message": f"duplicate case_key {c.case_key}"}})
            seen.add(c.case_key)
            db.add(models.TestCase(dataset_version_id=v.id, case_key=c.case_key, input=c.input, context=c.context, expected=c.expected, tags=c.tags, criteria=c.criteria))
        audit(db, project_id, cred, "dataset.import", v.id, {"cases": len(req.cases)})
        db.commit()
        return {"id": v.id, "dataset_id": dataset_id, "version_no": v.version_no, "case_count": len(req.cases)}

    # ---------- evaluations ----------
    @app.post("/v1/projects/{project_id}/evaluations/run", status_code=201)
    def run_evaluation(project_id: str, req: EvalRunReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        for s in req.evaluators:
            if s.get("type") not in ev_engine.KNOWN_TYPES + ["llm_judge"]:
                raise HTTPException(422, detail={"error": {"code": "validation", "message": f"unknown evaluator {s.get('type')}; known: {ev_engine.KNOWN_TYPES + ['llm_judge']}"}})
        cases: list[models.TestCase] = []
        if req.dataset_version_id:
            owned = (db.query(models.DatasetVersion)
                     .join(models.Dataset, models.DatasetVersion.dataset_id == models.Dataset.id)
                     .filter(models.DatasetVersion.id == req.dataset_version_id,
                             models.Dataset.project_id == project_id).first())
            if not owned:
                raise HTTPException(404, detail={"error": {"code": "not_found", "message": "dataset version not found in this project"}})
            cases = db.query(models.TestCase).filter_by(dataset_version_id=req.dataset_version_id).all()
            if not cases and not req.execution_ids:
                raise HTTPException(422, detail={"error": {"code": "validation", "message": "dataset version has no cases and no executions supplied"}})
        executions = [get_execution(db, project_id, eid) for eid in req.execution_ids]
        if not executions:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "execution_ids required (Loop evaluates recorded executions; live agent runs are ingested via SDK first)"}})
        run = models.EvaluationRun(project_id=project_id, dataset_version_id=req.dataset_version_id, evaluators=req.evaluators, status="completed")
        db.add(run); db.flush()
        # Deterministic and judge results are counted SEPARATELY: the
        # deterministic pass rate must never be improved by a judge pass
        # compensating for a deterministic failure in the same run.
        results, passed_n, determined_n = [], 0, 0
        judge_passed_n, judge_determined_n = 0, 0
        for ex in executions:
            exd = execution_to_dict(ex, app.state.storage)
            evs = events_for(db, ex.id, app.state.storage)
            case = _match_case(cases, ex)
            expected = (case.expected if case else {}) or {}
            for spec in req.evaluators:
                is_judge = spec.get("type") == "llm_judge"
                if is_judge:
                    r = run_judge(spec.get("config") or {}, exd, evs, expected,
                                  transport=getattr(app.state, "judge_transport", None))
                else:
                    r = ev_engine.evaluate_one(spec, exd, evs, expected)
                if r["passed"] is True:
                    if is_judge: judge_passed_n += 1; judge_determined_n += 1
                    else: passed_n += 1; determined_n += 1
                elif r["passed"] is False:
                    if is_judge: judge_determined_n += 1
                    else: determined_n += 1
                rec = models.EvaluationResult(run_id=run.id, execution_id=ex.id,
                        test_case_id=case.id if case else None, evaluator_type=r["evaluator_type"],
                        evaluator_version=r["evaluator_version"], passed=r["passed"], score=r["score"],
                        details=r["details"], input_hash=ev_engine.input_hash(exd, expected))
                db.add(rec)
                results.append({"execution_id": ex.id, "test_case_id": case.id if case else None, **r})
        errors = sum(1 for e in executions if e.status == "error")
        lat = [e.duration_ms for e in executions if e.duration_ms is not None]
        costs = [e.total_cost_usd for e in executions if e.total_cost_usd is not None]
        metrics = {"sample_count": len(executions), "result_count": len(results),
                   "deterministic_pass_rate": (passed_n / determined_n if determined_n else None),
                   "determined_count": determined_n, "passed_count": passed_n,
                   "judge_pass_rate": (judge_passed_n / judge_determined_n if judge_determined_n else None),
                   "judge_passed_count": judge_passed_n, "judge_determined_count": judge_determined_n,
                   "error_rate": (errors / len(executions) if executions else None),
                   "avg_latency_ms": (sum(lat) / len(lat) if lat else None),
                   "total_cost_usd": (sum(costs) if len(costs) == len(executions) and executions else None),
                   "cost_partial": bool(costs and len(costs) != len(executions)),
                   "evaluators_run": [s["type"] for s in req.evaluators]}
        run.metrics = metrics
        audit(db, project_id, cred, "evaluation.run", run.id, {"metrics": metrics})
        db.commit()
        proj_obj = db.query(models.Project).filter_by(id=project_id).first()
        webhook_info = None
        if proj_obj is not None and proj_obj.webhook_url and "evaluation.completed" in (proj_obj.webhook_events or []):
            webhook_info = _notify_webhook(app, proj_obj, {
                "event": "evaluation.completed", "project_id": project_id,
                "text": f"Loop evaluation {run.id[:8]} completed: pass rate {metrics.get('deterministic_pass_rate')} ({metrics.get('passed_count')}/{metrics.get('determined_count')} determined)",
                "run_id": run.id, "metrics": metrics})
        return {"id": run.id, "status": run.status, "metrics": metrics, "results": results, "webhook": webhook_info}

    @app.get("/v1/projects/{project_id}/evaluations")
    def list_evaluations(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep), limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        rows = db.query(models.EvaluationRun).filter_by(project_id=project_id).order_by(models.EvaluationRun.created_at.desc()).offset(offset).limit(limit).all()
        return {"evaluation_runs": [{"id": r.id, "status": r.status, "metrics": r.metrics, "evaluators": r.evaluators,
                                      "dataset_version_id": r.dataset_version_id, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]}

    @app.get("/v1/projects/{project_id}/evaluations/{run_id}")
    def get_evaluation(project_id: str, run_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        run = db.query(models.EvaluationRun).filter_by(id=run_id, project_id=project_id).first()
        if not run:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "evaluation run not found"}})
        res = db.query(models.EvaluationResult).filter_by(run_id=run_id).all()
        return {"id": run.id, "status": run.status, "metrics": run.metrics, "evaluators": run.evaluators,
                "results": [{"id": r.id, "execution_id": r.execution_id, "test_case_id": r.test_case_id, "evaluator_type": r.evaluator_type,
                             "evaluator_version": r.evaluator_version, "passed": r.passed, "score": r.score, "details": r.details, "input_hash": r.input_hash} for r in res]}

    @app.post("/v1/projects/{project_id}/evaluations/{run_id}/results/{result_id}/review")
    def review_result(project_id: str, run_id: str, result_id: str, req: ReviewReq,
                      cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        """Human review of an (often judge-indeterminate) result. Original evaluator verdict is preserved."""
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        if req.verdict not in ("pass", "fail", "uncertain"):
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "verdict must be pass|fail|uncertain"}})
        run = db.query(models.EvaluationRun).filter_by(id=run_id, project_id=project_id).first()
        if not run:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "evaluation run not found"}})
        res = db.query(models.EvaluationResult).filter_by(id=result_id, run_id=run_id).first()
        if not res:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "evaluation result not found"}})
        details = dict(res.details or {})
        details["human_review"] = {"verdict": req.verdict, "note": req.note,
                                   "reviewed_by_credential": cred.id, "role": cred.role,
                                   "at": datetime.now(timezone.utc).isoformat(),
                                   "original_passed": res.passed}
        res.details = details
        audit(db, project_id, cred, "evaluation.review", result_id, {"verdict": req.verdict})
        db.commit()
        return {"result_id": result_id, "verdict": req.verdict, "original_passed": res.passed, "details": details}

    # ---------- replay ----------
    @app.post("/v1/projects/{project_id}/replays", status_code=201)
    def create_replay(project_id: str, req: ReplayReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        ex = get_execution(db, project_id, req.execution_id)
        evs = events_for(db, ex.id, app.state.storage)
        if req.mode == "recorded":
            result = recorded_replay(evs)
        elif req.mode == "live":
            if not req.approved:
                raise HTTPException(403, detail={"error": {"code": "approval_required", "message": "live replay requires approved=true (explicit acknowledgement). Tools are mocked unless allowlisted."}})
            result = live_simulation(evs, req.config)
        else:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "mode must be recorded|live"}})
        run = models.ReplayRun(project_id=project_id, execution_id=ex.id, mode=req.mode, status="completed", config=req.config, result=result)
        db.add(run); audit(db, project_id, cred, "replay.create", run.id, {"mode": req.mode, "execution_id": ex.id}); db.commit()
        return {"id": run.id, "mode": req.mode, "execution_id": ex.id, "status": run.status, "result": result}

    @app.get("/v1/projects/{project_id}/replays")
    def list_replays(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep), limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        rows = db.query(models.ReplayRun).filter_by(project_id=project_id).order_by(models.ReplayRun.created_at.desc()).offset(offset).limit(limit).all()
        return {"replays": [{"id": r.id, "execution_id": r.execution_id, "mode": r.mode, "status": r.status, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]}

    @app.get("/v1/projects/{project_id}/replays/{replay_id}")
    def get_replay(project_id: str, replay_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        r = db.query(models.ReplayRun).filter_by(id=replay_id, project_id=project_id).first()
        if not r:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "replay not found"}})
        return {"id": r.id, "execution_id": r.execution_id, "mode": r.mode, "status": r.status, "config": r.config, "result": r.result}

    # ---------- compare & gates ----------
    @app.post("/v1/projects/{project_id}/compare", status_code=201)
    def compare(project_id: str, req: CompareReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        b = get_execution(db, project_id, req.baseline_execution_id)
        c = get_execution(db, project_id, req.candidate_execution_id)
        diff = compare_executions(execution_to_dict(b, app.state.storage), execution_to_dict(c, app.state.storage), events_for(db, b.id, app.state.storage), events_for(db, c.id, app.state.storage))
        comp = models.Comparison(project_id=project_id, baseline_execution_id=b.id, candidate_execution_id=c.id, diff=diff)
        db.add(comp); db.commit()
        return {"id": comp.id, "diff": diff}

    @app.post("/v1/projects/{project_id}/gates/run")
    def run_gate(project_id: str, req: GateReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        cand = db.query(models.EvaluationRun).filter_by(id=req.candidate_run_id, project_id=project_id).first() if req.candidate_run_id else None
        base = db.query(models.EvaluationRun).filter_by(id=req.baseline_run_id, project_id=project_id).first() if req.baseline_run_id else None
        out = evaluate_gate(req.config, {"id": cand.id, "metrics": cand.metrics} if cand else None,
                            {"id": base.id, "metrics": base.metrics} if base else None)
        proj = get_project_or_404(db, project_id)
        if proj.webhook_url and "gate.completed" in (proj.webhook_events or []):
            verdict = "PASSED" if out["passed"] else "FAILED"
            notif = _notify_webhook(app, proj, {
                "event": "gate.completed", "project_id": project_id,
                "text": f"Loop quality gate {verdict} for project {proj.name} (candidate run {out.get('candidate_run_id')})",
                "passed": out["passed"], "checks": out["checks"], "config": out["config"],
                "candidate_run_id": out.get("candidate_run_id"), "baseline_run_id": out.get("baseline_run_id")})
            out["webhook"] = notif
            audit(db, project_id, cred, "gate.webhook", project_id, {"delivered": notif.get("delivered"), "passed": out["passed"]})
            db.commit()
        return out

    # ---------- webhooks ----------
    @app.put("/v1/projects/{project_id}/webhook")
    def set_webhook(project_id: str, req: WebhookReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "webhook config requires owner/admin"}})
        if req.url and not (req.url.startswith("https://") or req.url.startswith("http://")):
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "url must be http(s)"}})
        if req.url and is_blocked_destination(req.url):
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "destination not allowed (private/reserved addresses are blocked; set LOOP_ALLOW_PRIVATE_DESTINATIONS=true for local dev)"}})
        proj = get_project_or_404(db, project_id)
        proj.webhook_url = req.url or None
        if req.secret is not None:
            proj.webhook_secret = req.secret or None
        proj.webhook_events = req.events or []
        audit(db, project_id, cred, "webhook.configure", project_id, {"events": proj.webhook_events, "url_host": (req.url or "")[:60]})
        db.commit()
        return {"configured": bool(proj.webhook_url), "events": proj.webhook_events}

    @app.post("/v1/projects/{project_id}/webhook/test")
    def test_webhook(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "requires owner/admin"}})
        proj = get_project_or_404(db, project_id)
        result = _notify_webhook(app, proj, {"event": "webhook.test", "project_id": project_id,
                                             "text": "Loop webhook test ping", "at": datetime.now(timezone.utc).isoformat()})
        audit(db, project_id, cred, "webhook.test", project_id, {"delivered": result.get("delivered")})
        db.commit()
        return result

    # ---------- quota & schedules ----------
    @app.put("/v1/projects/{project_id}/quota")
    def set_quota(project_id: str, req: QuotaReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "quota config requires owner/admin"}})
        if req.monthly_quota is not None and req.monthly_quota < 0:
            raise HTTPException(422, detail={"error": {"code": "validation", "message": "monthly_quota must be >= 0 or null"}})
        proj = get_project_or_404(db, project_id)
        proj.monthly_quota = req.monthly_quota
        audit(db, project_id, cred, "quota.configure", project_id, {"monthly_quota": req.monthly_quota})
        db.commit()
        return {"project_id": project_id, "monthly_quota": proj.monthly_quota}

    @app.post("/v1/projects/{project_id}/schedules", status_code=201)
    def create_schedule(project_id: str, req: ScheduleReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        for s in req.evaluators:
            if s.get("type") not in ev_engine.KNOWN_TYPES + ["llm_judge"]:
                raise HTTPException(422, detail={"error": {"code": "validation", "message": f"unknown evaluator {s.get('type')}"}})
        existing = db.query(models.EvaluationSchedule).filter_by(project_id=project_id, name=req.name).first()
        if existing:
            raise HTTPException(409, detail={"error": {"code": "conflict", "message": "schedule with this name exists"}})
        sch = models.EvaluationSchedule(project_id=project_id, name=req.name, dataset_version_id=req.dataset_version_id,
                                        execution_ids=req.execution_ids or [], evaluators=req.evaluators or [], enabled=req.enabled)
        db.add(sch); audit(db, project_id, cred, "schedule.create", req.name, {})
        db.commit()
        return {"id": sch.id, "name": sch.name, "enabled": sch.enabled, "project_id": project_id}

    @app.get("/v1/projects/{project_id}/schedules")
    def list_schedules(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        rows = db.query(models.EvaluationSchedule).filter_by(project_id=project_id).all()
        return {"schedules": [{"id": s.id, "name": s.name, "enabled": s.enabled, "dataset_version_id": s.dataset_version_id,
                               "execution_ids": s.execution_ids, "evaluators": s.evaluators, "last_run_id": s.last_run_id,
                               "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None} for s in rows]}

    @app.delete("/v1/projects/{project_id}/schedules/{schedule_id}")
    def delete_schedule(project_id: str, schedule_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        sch = db.query(models.EvaluationSchedule).filter_by(id=schedule_id, project_id=project_id).first()
        if not sch:
            raise HTTPException(404, detail={"error": {"code": "not_found", "message": "schedule not found"}})
        db.delete(sch); db.commit()
        return {"deleted": True, "id": schedule_id}

    @app.post("/v1/projects/{project_id}/schedules/run-due")
    def run_due_schedules(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        """Run every enabled schedule now (call from cron/CI). Returns per-schedule outcomes."""
        if cred.project_id != project_id or cred.role == "viewer":
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "insufficient role"}})
        results = []
        for sch in db.query(models.EvaluationSchedule).filter_by(project_id=project_id, enabled=True).all():
            try:
                out = run_evaluation(project_id, EvalRunReq(dataset_version_id=sch.dataset_version_id,
                                        execution_ids=list(sch.execution_ids or []), evaluators=list(sch.evaluators or [])),
                                     cred=cred, db=db)
                sch.last_run_id = out["id"]; sch.last_run_at = datetime.now(timezone.utc); db.commit()
                results.append({"schedule": sch.name, "ok": True, "run_id": out["id"], "metrics": out["metrics"]})
            except HTTPException as e:
                results.append({"schedule": sch.name, "ok": False, "error": e.detail})
            except Exception as e:
                results.append({"schedule": sch.name, "ok": False, "error": str(e)[:200]})
        return {"ran": len(results), "results": results}

    # ---------- retention & audit ----------
    @app.post("/v1/projects/{project_id}/retention/run")
    def run_retention(project_id: str, req: RetentionReq, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "retention requires owner/admin"}})
        proj = get_project_or_404(db, project_id)
        cutoff = datetime.now(timezone.utc) - timedelta(days=proj.retention_days)
        rows = db.query(models.Execution).filter(models.Execution.project_id == project_id, models.Execution.created_at < cutoff).all()
        ids = [r.id for r in rows]
        blobs_deleted = 0
        if not req.dry_run:
            refs: list = []
            for r in rows:
                for field in (r.output, r.input_data, r.error):
                    _collect_refs(field, refs)
            if ids:
                for (payload,) in db.query(models.Event.payload).filter(models.Event.execution_id.in_(ids)).all():
                    _collect_refs(payload, refs)
            for eid in ids:
                db.query(models.Event).filter_by(execution_id=eid).delete()
                db.query(models.Span).filter_by(execution_id=eid).delete()
                db.query(models.Execution).filter_by(id=eid).delete()
            audit(db, project_id, cred, "retention.run", project_id, {"deleted": len(ids), "cutoff": cutoff.isoformat()})
            db.commit()
            blobs_deleted = _delete_refs(app.state.storage, refs)
        return {"dry_run": req.dry_run, "would_delete_or_deleted": len(ids), "cutoff": cutoff.isoformat(), "retention_days": proj.retention_days, "blobs_deleted": blobs_deleted}

    @app.get("/v1/projects/{project_id}/audit")
    def get_audit(project_id: str, cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(db_dep), limit: int = Query(100, ge=1, le=500)):
        if cred.project_id != project_id or cred.role not in ("owner", "admin"):
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "audit requires owner/admin"}})
        rows = db.query(models.AuditLog).filter_by(project_id=project_id).order_by(models.AuditLog.created_at.desc()).limit(limit).all()
        return {"audit": [{"id": a.id, "action": a.action, "target": a.target, "details": a.details, "created_at": a.created_at.isoformat() if a.created_at else None} for a in rows]}

    return app


def _notify_webhook(app, proj: models.Project, payload: dict) -> dict:
    """POST a signed JSON notification (Slack-compatible `text` field included
    by callers). Never raises into request handling."""
    import httpx as _httpx
    if not proj.webhook_url:
        return {"configured": False}
    if is_blocked_destination(proj.webhook_url):
        return {"configured": True, "delivered": False, "error": "destination_blocked"}
    body = json.dumps(payload, default=str).encode()
    headers = {"Content-Type": "application/json"}
    if proj.webhook_secret:
        headers["X-Loop-Signature"] = "sha256=" + hmac.new(proj.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    try:
        injected = getattr(app.state, "webhook_transport", None)
        if injected is None:
            from .netguard import PinnedTransport
            injected = PinnedTransport(total_timeout=5)
        with _httpx.Client(timeout=5, transport=injected, trust_env=False) as c:
            r = c.post(proj.webhook_url, content=body, headers=headers)
        return {"configured": True, "delivered": r.status_code < 300, "status": r.status_code}
    except Exception as e:
        log.warning("webhook delivery failed: %s", type(e).__name__)
        return {"configured": True, "delivered": False, "error": "delivery_failed"}


def _event_cost(model: str | None, usage: dict, payload: dict):
    if isinstance(payload.get("cost_usd"), (int, float)):
        return float(payload["cost_usd"])
    if model in PRICING_PER_1M:
        pin, pout = PRICING_PER_1M[model]
        return (int(usage.get("prompt_tokens") or 0) * pin + int(usage.get("completion_tokens") or 0) * pout) / 1_000_000
    return None


def _match_case(cases, execution):
    if not cases:
        return None
    ext = execution.external_id or ""
    for c in cases:
        inp = c.input or {}
        if str(inp.get("execution_external_id", "")) == ext or c.case_key == ext:
            return c
    if len(cases) == 1:
        return cases[0]
    return None


app = create_app()
