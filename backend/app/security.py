from __future__ import annotations
import hashlib, secrets, time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session
from .db import get_db
from . import models

ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2, "owner": 3}
_buckets: dict[str, list[float]] = defaultdict(list)


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def hash_password(password: str) -> str:
    import base64, os
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2_sha256$200000${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    import base64, hmac
    if not stored:
        return False
    try:
        _, iters, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), hash_b64)
    except Exception:
        return False


def mint_key() -> tuple[str, str, str]:
    raw = "lp_" + secrets.token_urlsafe(32)
    return raw, hash_key(raw), raw[:11]


def check_rate(key_id: str, limit_per_min: int, db=None, backend: str = "memory") -> None:
    if backend == "db" and db is not None:
        from datetime import timedelta
        from . import models as _m
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=120)
        db.query(_m.RateHit).filter(_m.RateHit.ts < cutoff).delete(synchronize_session=False)
        window_start = datetime.now(timezone.utc) - timedelta(seconds=60)
        count = db.query(_m.RateHit).filter(_m.RateHit.credential_id == key_id, _m.RateHit.ts >= window_start).count()
        if count >= limit_per_min:
            db.commit()
            raise HTTPException(429, detail={"error": {"code": "rate_limited", "message": "rate limit exceeded"}})
        db.add(_m.RateHit(credential_id=key_id))
        db.commit()
        return
    now_t = time.time()
    b = _buckets[key_id]
    b[:] = [t for t in b if now_t - t < 60]
    if len(b) >= limit_per_min:
        raise HTTPException(429, detail={"error": {"code": "rate_limited", "message": "rate limit exceeded"}})
    b.append(now_t)


def mint_session_token() -> tuple[str, str]:
    raw = "ls_" + secrets.token_urlsafe(32)
    return raw, hash_key(raw)


class _Actor:
    """Resolved caller (API key or dashboard session) with the attributes
    route handlers rely on. Session actors carry the session's project/role."""

    def __init__(self, id_, project_id, user_id, role):
        self.id = id_
        self.project_id = project_id
        self.user_id = user_id
        self.role = role


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def resolve_actor(raw: str | None, db: Session):
    """Resolve a bearer token: 'lp_' API keys (SDK/programmatic) or 'ls_'
    short-lived dashboard sessions exchanged from an API key."""
    if not raw:
        raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "API key required"}})
    if raw.startswith("lp_"):
        cred = db.query(models.ApiCredential).filter_by(key_hash=hash_key(raw)).first()
        if not cred or cred.revoked_at is not None:
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "invalid or revoked API key"}})
        if cred.expires_at and _aware(cred.expires_at) < datetime.now(timezone.utc):
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "API key expired"}})
        cred.last_used_at = datetime.now(timezone.utc)
        db.commit()
        return cred
    if raw.startswith("ls_"):
        sess = db.query(models.SessionToken).filter_by(token_hash=hash_key(raw)).first()
        if not sess or sess.revoked_at is not None:
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "invalid or revoked session"}})
        if _aware(sess.expires_at) < datetime.now(timezone.utc):
            raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "session expired"}})
        return _Actor(f"ses:{sess.id}", sess.project_id, sess.user_id, sess.role)
    raise HTTPException(401, detail={"error": {"code": "unauthenticated", "message": "API key required"}})


def get_credential(request: Request, authorization: str | None = Header(None), x_api_key: str | None = Header(None)):
    from sqlalchemy.orm import sessionmaker
    _engine = getattr(request.app.state, "engine", None)
    db = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)() if _engine is not None else next(get_db())
    from .config import get_settings
    raw = None
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:].strip()
    elif x_api_key:
        raw = x_api_key.strip()
    actor = resolve_actor(raw, db)
    _s = get_settings()
    check_rate(actor.id, _s.rate_limit_per_minute, db=db, backend=_s.rate_limit_backend)
    try:
        yield actor
    finally:
        db.close()


def require_project(project_id: str, min_role: str = "viewer"):
    def dep(cred: models.ApiCredential = Depends(get_credential), db: Session = Depends(get_db)) -> models.ApiCredential:
        if cred.project_id != project_id:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": "key not scoped to this project"}})
        if ROLE_RANK.get(cred.role, -1) < ROLE_RANK[min_role]:
            raise HTTPException(403, detail={"error": {"code": "forbidden", "message": f"requires role {min_role}"}})
        return cred
    return dep


def audit(db: Session, project_id: str, cred: models.ApiCredential | None, action: str, target: str | None = None, details: dict | None = None):
    db.add(models.AuditLog(project_id=project_id, actor_user_id=getattr(cred, "user_id", None), action=action, target=target, details=details or {}))
