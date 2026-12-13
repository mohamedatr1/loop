from __future__ import annotations
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Float, Boolean, JSON, DateTime, ForeignKey, UniqueConstraint, Index, Text
from sqlalchemy.orm import relationship
from .db import Base


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"
    id = Column(String, primary_key=True, default=uid)
    name = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=now)


class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=uid)
    org_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    email = Column(String, nullable=False, default="owner@localhost", index=True)
    password_hash = Column(String, nullable=True)  # pbkdf2-sha256, set when account registers with a password
    oidc_sub = Column(String, nullable=True, index=True)  # IdP subject for SSO users
    created_at = Column(DateTime(timezone=True), default=now)


class Project(Base):
    __tablename__ = "projects"
    id = Column(String, primary_key=True, default=uid)
    org_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    capture_policy = Column(String, nullable=False, default="redacted")  # full|redacted|metadata_only
    retention_days = Column(Integer, nullable=False, default=90)
    webhook_url = Column(String, nullable=True)
    webhook_secret = Column(String, nullable=True)
    webhook_events = Column(JSON, nullable=False, default=list)  # e.g. ["gate.completed"]
    monthly_quota = Column(Integer, nullable=True)  # max new executions/month; null = unlimited
    created_at = Column(DateTime(timezone=True), default=now)


class ProjectMember(Base):
    __tablename__ = "project_members"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    role = Column(String, nullable=False, default="member")  # owner|admin|member|viewer
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)


class Environment(Base):
    __tablename__ = "environments"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "name"),)


class Agent(Base):
    __tablename__ = "agents"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    version = Column(String, nullable=False, default="1")
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)


class ApiCredential(Base):
    __tablename__ = "api_credentials"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    name = Column(String, nullable=False)
    key_hash = Column(String, nullable=False, unique=True, index=True)
    prefix = Column(String, nullable=False)
    role = Column(String, nullable=False, default="member")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class Execution(Base):
    __tablename__ = "executions"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    environment_id = Column(String, ForeignKey("environments.id"), nullable=True)
    agent_id = Column(String, ForeignKey("agents.id"), nullable=True)
    external_id = Column(String, nullable=True)
    agent_name = Column(String, nullable=True, index=True)
    agent_version = Column(String, nullable=True)
    model = Column(String, nullable=True)
    environment_name = Column(String, nullable=True)
    status = Column(String, nullable=False, default="running", index=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Float, nullable=True)
    output = Column(JSON, nullable=True)
    error = Column(JSON, nullable=True)
    input_data = Column(JSON, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    total_cost_usd = Column(Float, nullable=True)
    cost_estimated = Column(Boolean, nullable=False, default=False)
    input_hash = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("project_id", "external_id"), Index("ix_exec_proj_created", "project_id", "created_at"))


class Span(Base):
    __tablename__ = "spans"
    id = Column(String, primary_key=True, default=uid)
    execution_id = Column(String, ForeignKey("executions.id", ondelete="CASCADE"), nullable=False, index=True)
    span_id = Column(String, nullable=False)
    parent_span_id = Column(String, nullable=True)
    name = Column(String, nullable=True)
    kind = Column(String, nullable=True)
    status = Column(String, nullable=True)
    __table_args__ = (UniqueConstraint("execution_id", "span_id"),)


class Event(Base):
    __tablename__ = "events"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    execution_id = Column(String, ForeignKey("executions.id", ondelete="CASCADE"), nullable=False, index=True)
    client_event_id = Column(String, nullable=False)
    sequence_no = Column(Integer, nullable=False)
    type = Column(String, nullable=False, index=True)
    span_id = Column(String, nullable=True)
    parent_span_id = Column(String, nullable=True)
    name = Column(String, nullable=True)
    payload = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint("project_id", "client_event_id"),
        UniqueConstraint("execution_id", "sequence_no"),
        Index("ix_event_exec_seq", "execution_id", "sequence_no"),
    )


class Quarantine(Base):
    __tablename__ = "quarantine"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    client_event_id = Column(String, nullable=True)
    reason = Column(String, nullable=False)
    raw = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class Dataset(Base):
    __tablename__ = "datasets"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("project_id", "name"),)


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    id = Column(String, primary_key=True, default=uid)
    dataset_id = Column(String, ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    provenance = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("dataset_id", "version_no"),)


class TestCase(Base):
    __tablename__ = "test_cases"
    id = Column(String, primary_key=True, default=uid)
    dataset_version_id = Column(String, ForeignKey("dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    case_key = Column(String, nullable=False)
    input = Column(JSON, nullable=False, default=dict)
    context = Column(JSON, nullable=False, default=dict)
    expected = Column(JSON, nullable=False, default=dict)
    tags = Column(JSON, nullable=False, default=list)
    criteria = Column(JSON, nullable=False, default=dict)
    __table_args__ = (UniqueConstraint("dataset_version_id", "case_key"),)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    dataset_version_id = Column(String, ForeignKey("dataset_versions.id"), nullable=True)
    evaluators = Column(JSON, nullable=False, default=list)
    status = Column(String, nullable=False, default="completed")
    metrics = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id = Column(String, primary_key=True, default=uid)
    run_id = Column(String, ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id = Column(String, ForeignKey("executions.id"), nullable=True, index=True)
    test_case_id = Column(String, ForeignKey("test_cases.id"), nullable=True)
    evaluator_type = Column(String, nullable=False)
    evaluator_version = Column(String, nullable=False, default="1")
    passed = Column(Boolean, nullable=True)
    score = Column(Float, nullable=True)
    details = Column(JSON, nullable=False, default=dict)
    input_hash = Column(String, nullable=True)


class ReplayRun(Base):
    __tablename__ = "replay_runs"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    execution_id = Column(String, ForeignKey("executions.id"), nullable=False, index=True)
    mode = Column(String, nullable=False)  # recorded|live
    status = Column(String, nullable=False, default="completed")
    config = Column(JSON, nullable=False, default=dict)
    result = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)


class Comparison(Base):
    __tablename__ = "comparisons"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    baseline_execution_id = Column(String, nullable=False)
    candidate_execution_id = Column(String, nullable=False)
    diff = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)


class EvaluationSchedule(Base):
    __tablename__ = "evaluation_schedules"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    dataset_version_id = Column(String, ForeignKey("dataset_versions.id"), nullable=True)
    execution_ids = Column(JSON, nullable=False, default=list)
    evaluators = Column(JSON, nullable=False, default=list)
    enabled = Column(Boolean, nullable=False, default=True)
    last_run_id = Column(String, nullable=True)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("project_id", "name"),)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id = Column(String, primary_key=True, default=uid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class OidcState(Base):
    """One-time OIDC authorization state (shared across instances via DB)."""
    __tablename__ = "oidc_states"
    id = Column(String, primary_key=True, default=uid)
    state_hash = Column(String, nullable=False, unique=True, index=True)
    nonce = Column(String, nullable=False)
    code_verifier = Column(String, nullable=False)  # server-side only; needed at token exchange
    redirect_uri = Column(String, nullable=False)
    issuer = Column(String, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class SessionToken(Base):
    """Short-lived dashboard session exchanged from a long-lived API key.

    The browser holds only this token (sessionStorage); the API key itself
    never needs to persist in browser storage. SDKs keep using API keys.
    """
    __tablename__ = "session_tokens"
    id = Column(String, primary_key=True, default=uid)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True)
    role = Column(String, nullable=False, default="member")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class RateHit(Base):
    __tablename__ = "rate_hits"
    id = Column(String, primary_key=True, default=uid)
    credential_id = Column(String, nullable=False, index=True)
    ts = Column(DateTime(timezone=True), nullable=False, default=now, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    actor_user_id = Column(String, nullable=True)
    action = Column(String, nullable=False)
    target = Column(String, nullable=True)
    details = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)
