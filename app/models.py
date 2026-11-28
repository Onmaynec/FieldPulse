from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON,
    String, Text, UniqueConstraint, text
)
from .db import Base

def uid():
    return uuid4().hex

def now():
    return datetime.now(timezone.utc)

def pk():
    return Column(String(32), primary_key=True, default=uid)

class Organization(Base):
    __tablename__ = "organizations"
    id = pk()
    name = Column(String(160), unique=True, nullable=False)

class User(Base):
    __tablename__ = "users"
    id = pk()
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(200), unique=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(20), nullable=False, index=True)
    skills = Column(JSON, nullable=False, default=list)
    area = Column(String(80), default="")
    active = Column(Boolean, default=True, nullable=False)
    access_scope = Column(JSON, nullable=True)
    mfa_secret = Column(Text, nullable=True)
    mfa_pending = Column(Text, nullable=True)
    mfa_pending_until = Column(DateTime(timezone=True), nullable=True)
    mfa_last_step = Column(Integer, nullable=True)

class Site(Base):
    __tablename__ = "sites"
    id = pk()
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    city = Column(String(80), nullable=False)
    area = Column(String(80), nullable=False)
    timezone = Column(String(80), nullable=False, default="Europe/Moscow")
    department = Column(String(80), nullable=False, default="", server_default="")

class Asset(Base):
    __tablename__ = "assets"
    id = pk()
    site_id = Column(String(32), ForeignKey("sites.id"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    kind = Column(String(40), nullable=False)

class SLAPolicy(Base):
    __tablename__ = "sla_policies"
    id = pk()
    name = Column(String(120), nullable=False)
    priority = Column(String(2), nullable=False)
    reaction_minutes = Column(Integer, nullable=False)
    resolution_minutes = Column(Integer, nullable=False)
    allowed_pauses = Column(JSON, nullable=False, default=list)

class Contract(Base):
    __tablename__ = "contracts"
    id = pk()
    site_id = Column(String(32), ForeignKey("sites.id"), nullable=False, unique=True)
    policy_ids = Column(JSON, nullable=False)
    calendar = Column(JSON, nullable=False)

class Shift(Base):
    __tablename__ = "shifts"
    id = pk()
    engineer_id = Column(String(32), ForeignKey("users.id"), nullable=False, index=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)

class Ticket(Base):
    __tablename__ = "tickets"
    id = pk()
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=False, index=True)
    site_id = Column(String(32), ForeignKey("sites.id"), nullable=False, index=True)
    asset_id = Column(String(32), ForeignKey("assets.id"), nullable=False)
    creator_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    assignee_id = Column(String(32), ForeignKey("users.id"), nullable=True, index=True)
    priority = Column(String(2), nullable=False)
    kind = Column(String(40), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(24), nullable=False, default="new", index=True)
    version = Column(Integer, nullable=False, default=1)
    policy_snapshot = Column(JSON, nullable=False)
    reaction_deadline = Column(DateTime(timezone=True), nullable=False)
    resolution_deadline = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    duplicate_of = Column(String(32), nullable=True)
    __table_args__ = (Index("ix_ticket_site_kind_time", "site_id", "kind", "created_at"),
                      Index("ix_ticket_created_seek", "created_at", "id"))

class Event(Base):
    __tablename__ = "events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False, index=True)
    actor_id = Column(String(32), ForeignKey("users.id"), nullable=True)
    event_key = Column(String(150), unique=True, nullable=False)
    type = Column(String(50), nullable=False)
    at = Column(DateTime(timezone=True), nullable=False, default=now)
    data = Column(JSON, nullable=False, default=dict)

class Pause(Base):
    __tablename__ = "pauses"
    id = pk()
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False, index=True)
    reason = Column(String(40), nullable=False)
    actor_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)

class Worklog(Base):
    __tablename__ = "worklogs"
    id = pk()
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False, index=True)
    engineer_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    action_uuid = Column(String(36), nullable=False)
    request_hash = Column(String(64), nullable=True)
    base_version = Column(Integer, nullable=True)
    applied_version = Column(Integer, nullable=True)
    summary = Column(String(2000), nullable=False, default="")
    checklist = Column(JSON, nullable=False, default=dict)
    materials = Column(JSON, nullable=False, default=list)
    client_at = Column(DateTime(timezone=True), nullable=False)
    server_at = Column(DateTime(timezone=True), nullable=False, default=now)
    __table_args__ = (UniqueConstraint("engineer_id", "action_uuid", name="uq_worklog_action"),)

class Attachment(Base):
    __tablename__ = "attachments"
    id = pk()
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False, index=True)
    worklog_id = Column(String(32), ForeignKey("worklogs.id"), nullable=True)
    uploader_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    storage_key = Column(String(180), unique=True, nullable=False)
    thumb_key = Column(String(180), nullable=False)
    checksum = Column(String(64), nullable=False)
    mime = Column(String(40), nullable=False)
    size = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)

class Act(Base):
    __tablename__ = "acts"
    id = pk()
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    status = Column(String(24), nullable=False, default="pending")
    content = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decided_by = Column(String(32), ForeignKey("users.id"), nullable=True)
    reason = Column(String(1000), nullable=True)
    __table_args__ = (UniqueConstraint("ticket_id", "version", name="uq_act_version"),)

class Idempotency(Base):
    __tablename__ = "idempotency"
    id = pk()
    actor_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    route = Column(String(100), nullable=False)
    client_uuid = Column(String(80), nullable=False)
    request_hash = Column(String(64), nullable=False)
    response = Column(JSON, nullable=False)
    __table_args__ = (UniqueConstraint("actor_id", "route", "client_uuid", name="uq_idempotency"),)

class Outbox(Base):
    __tablename__ = "outbox"
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(160), nullable=False, unique=True)
    recipient = Column(String(200), nullable=False)
    subject = Column(String(200), nullable=False)
    body = Column(String(2000), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    sent_at = Column(DateTime(timezone=True), nullable=True)

class BoardEvent(Base):
    __tablename__ = "board_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    org_id = Column(String(32), ForeignKey("organizations.id"), nullable=True, index=True)
    ticket_id = Column(String(32), ForeignKey("tickets.id"), nullable=False)
    kind = Column(String(40), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)

class AuthAttempt(Base):
    __tablename__ = "auth_attempts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    fingerprint = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)


class AdminAudit(Base):
    __tablename__ = "admin_audit"
    id = Column(Integer, primary_key=True, autoincrement=True)
    actor_id = Column(String(32), ForeignKey("users.id"), nullable=False)
    action = Column(String(80), nullable=False)
    target = Column(String(160), nullable=False)
    data = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)

class TicketView(Base):
    """Per-user saved filters; never used as an authorization boundary."""
    __tablename__ = "ticket_views"
    id = pk()
    user_id = Column(String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(60), nullable=False)
    filters = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_ticket_view_user_name"),)


class WorkerCycle(Base):
    """Persistent health record for a single worker process role."""
    __tablename__ = "worker_cycles"
    id = Column(String(32), primary_key=True)
    last_started_at = Column(DateTime(timezone=True), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    last_failure_at = Column(DateTime(timezone=True), nullable=True)
    last_duration_ms = Column(Integer, nullable=True)
    last_emitted = Column(Integer, nullable=False, default=0)
    cycles = Column(Integer, nullable=False, default=0)
    failures = Column(Integer, nullable=False, default=0)
    last_error_type = Column(String(80), nullable=True)


class OperationalIncident(Base):
    """One durable incident per loss-of-service interval; no ticket payloads."""
    __tablename__ = "operational_incidents"
    id = pk()
    source = Column(String(32), nullable=False, default="sla", index=True)
    state = Column(String(16), nullable=False)  # stale / error / unknown
    opened_at = Column(DateTime(timezone=True), nullable=False, default=now)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=now)
    recovered_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by_id = Column(String(32), ForeignKey("users.id"), nullable=True)
    __table_args__ = (
        Index("uq_operational_incident_open_source", "source", unique=True,
              postgresql_where=text("recovered_at IS NULL"),
              sqlite_where=text("recovered_at IS NULL")),
    )


class IncidentDelivery(Base):
    """Independent retry journal for optional operator-configured HTTPS webhooks."""
    __tablename__ = "incident_deliveries"
    id = pk()
    incident_id = Column(String(32), ForeignKey("operational_incidents.id"),
                         nullable=False, index=True)
    event = Column(String(12), nullable=False)  # opened / recovered
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, default=now, index=True)
    attempts = Column(Integer, nullable=False, default=0)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    last_error_type = Column(String(80), nullable=True)
    __table_args__ = (
        UniqueConstraint("incident_id", "event", name="uq_incident_delivery_event"),
    )


class MonitorCycle(Base):
    """Independent watchdog health: stale monitor is visible to operators."""
    __tablename__ = "monitor_cycles"
    id = Column(String(32), primary_key=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    cycles = Column(Integer, nullable=False, default=0)

class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id = pk()
    user_id = Column(String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    csrf_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    user_agent = Column(String(200), nullable=False, default="")


class PasswordReset(Base):
    __tablename__ = "password_resets"
    id = pk()
    user_id = Column(String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class SecurityAudit(Base):
    __tablename__ = "security_audit"
    id = Column(Integer, primary_key=True, autoincrement=True)
    actor_id = Column(String(32), ForeignKey("users.id"), nullable=True)
    action = Column(String(80), nullable=False)
    target = Column(String(160), nullable=False)
    data = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=now)
