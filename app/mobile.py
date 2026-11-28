"""Offline action replay: each UUID is processed once, conflicts are explicit and preserved."""
import base64
import hashlib
import math
import binascii
import io
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .api import emit, fmt, serialize_ticket, template, ticket_for
from .db import get_db
from .models import Attachment, Ticket, User, Worklog, now
from .security import current_user, roles
from .ticket_queries import visibility
from .media import save_image, read_image

router = APIRouter(prefix="/api/v1")

class Photo(BaseModel):
    name: str = Field(max_length=120)
    data: str = Field(max_length=15000000)

class Action(BaseModel):
    @field_validator("client_at")
    @classmethod
    def timestamp_with_zone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("client_at requires timezone")
        return value

    uuid: uuid.UUID
    ticket_id: str
    base_version: int = Field(ge=1)
    previous_uuid: uuid.UUID | None = None
    client_at: datetime
    summary: str = Field(default="", max_length=2000)
    checklist: dict[str, bool] = Field(default_factory=dict)
    materials: list[dict] = Field(default_factory=list, max_length=30)
    photos: list[Photo] = Field(default_factory=list, max_length=5)

class Batch(BaseModel):
    actions: list[Action] = Field(max_length=30)

@router.post("/mobile/sync")
def sync(batch: Batch, user: User = Depends(roles("engineer")),
         db: Session = Depends(get_db)):
    results = []
    advanced = {}
    for action in batch.actions:
        try:
            result = apply_action(db, user, action, advanced)
            results.append(result)
        finally:
            # Every item has an independent transaction, including conflicts and
            # duplicates. Never retain locks between unrelated queue items.
            db.rollback()
    return {"results": results, "server_at": fmt(now())}


def apply_action(db, user, action, advanced):
    key = str(action.uuid)
    # Keep fingerprints of pre-v0.8 clients stable. New chains are explicit.
    body = action.model_dump(mode="json", exclude={"uuid"})
    if action.previous_uuid is None:
        body.pop("previous_uuid", None)
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    if db.bind.dialect.name == "postgresql":
        # UUID uniqueness is per engineer, even across different tickets.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                   {"key": "mobile:" + user.id + ":" + key})
    previous = db.scalar(select(Worklog).where(
        Worklog.engineer_id == user.id, Worklog.action_uuid == key))
    if previous:
        if previous.request_hash is not None and previous.request_hash != fingerprint:
            return {"uuid": key, "status": "conflict", "reason": "UUID_REUSED_WITH_DIFFERENT_PAYLOAD"}
        if previous.applied_version is not None:
            advanced[previous.ticket_id] = {"base": previous.base_version, "version": previous.applied_version}
        return {"uuid": key, "status": "duplicate", "worklog_id": previous.id,
                "server_at": fmt(previous.server_at), "server_version": previous.applied_version}
    t = db.scalar(select(Ticket).where(Ticket.id == action.ticket_id).with_for_update())
    if not t or t.assignee_id != user.id:
        return {"uuid": key, "status": "conflict", "reason": "NOT_ASSIGNED"}
    chain = advanced.get(t.id)
    if action.previous_uuid is not None:
        predecessor = db.scalar(select(Worklog).where(
            Worklog.engineer_id == user.id, Worklog.ticket_id == t.id,
            Worklog.action_uuid == str(action.previous_uuid)))
        sequential = (predecessor is not None and predecessor.base_version == action.base_version
                      and predecessor.applied_version == t.version)
        valid_version = sequential
    else:
        sequential = (chain is not None and chain["base"] == action.base_version
                      and chain["version"] == t.version)
        valid_version = t.version == action.base_version or sequential
    if not valid_version or t.status not in ("accepted", "in_progress", "returned"):
        return {"uuid": key, "status": "conflict", "reason": "VERSION_OR_STATUS",
                "server_version": t.version, "server_status": t.status}
    required = set(template(db, t))
    if not set(action.checklist).issubset(required):
        return {"uuid": key, "status": "invalid", "reason": "UNKNOWN_CHECKLIST_ITEM"}
    if any(not isinstance(m.get("name"), str) or not m["name"].strip() or len(m["name"]) > 150
           or type(m.get("quantity")) not in (int, float)
           or not math.isfinite(m["quantity"]) or m["quantity"] < 0 for m in action.materials):
        return {"uuid": key, "status": "invalid", "reason": "INVALID_MATERIAL"}
    try:
        decoded = [(p.name, base64.b64decode(p.data, validate=True)) for p in action.photos]
        if any(len(raw) > 10 * 1024 * 1024 for _, raw in decoded):
            raise ValueError("FILE_TOO_LARGE")
    except (binascii.Error, ValueError) as exc:
        return {"uuid": key, "status": "invalid", "reason": str(exc)}
    w = Worklog(ticket_id=t.id, engineer_id=user.id, action_uuid=key,
                request_hash=fingerprint, base_version=action.base_version,
                applied_version=t.version + 1, summary=action.summary,
                checklist=action.checklist, materials=action.materials,
                client_at=action.client_at, server_at=now())
    db.add(w)
    db.flush()
    for _, raw in decoded:
        image = save_image(raw, t.id)
        db.add(Attachment(ticket_id=t.id, worklog_id=w.id, uploader_id=user.id, **image))
    t.version += 1
    emit(db, t, "worklog_synced", user.id,
         {"worklog_id": w.id, "client_at": fmt(w.client_at),
          "server_at": fmt(w.server_at), "photo_count": len(decoded)},
         key="sync:" + user.id + ":" + key)
    db.commit()
    advanced[t.id] = {"base": action.base_version, "version": t.version}
    return {"uuid": key, "status": "applied", "worklog_id": w.id,
            "server_at": fmt(w.server_at), "server_version": t.version}

@router.post("/tickets/{ticket_id}/attachments")
async def upload_photo(ticket_id: str, file: UploadFile = File(...),
                       user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    t = db.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    t = ticket_for(db, user, t)
    allowed = ("new", "triage") if user.role == "client" else ("accepted", "in_progress", "returned")
    if t.status not in allowed or user.role not in ("client", "engineer"):
        raise HTTPException(409, detail="Для заявки нельзя загружать фото")
    raw = await file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(413, detail="Лимит файла 10 МБ")
    image = save_image(raw, t.id)
    a = Attachment(ticket_id=t.id, uploader_id=user.id, **image)
    db.add(a)
    emit(db, t, "photo_uploaded", user.id, {"checksum": image["checksum"]})
    db.commit()
    return {"id": a.id, "checksum": a.checksum}

@router.get("/tickets/{ticket_id}/attachments")
def list_photos(ticket_id: str, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    t = ticket_for(db, user, ticket_id)
    return [{"id": a.id, "mime": a.mime, "size": a.size, "checksum": a.checksum}
            for a in db.scalars(select(Attachment).where(Attachment.ticket_id == t.id))]

@router.get("/attachments/{attachment_id}")
def get_photo(attachment_id: str, thumb: bool = False,
              user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    from fastapi.responses import Response
    a = db.scalar(select(Attachment).join(Ticket, Ticket.id == Attachment.ticket_id)
                  .where(Attachment.id == attachment_id, visibility(user)))
    if not a:
        raise HTTPException(404, detail="Фото не найдено")
    return Response(read_image(a.thumb_key if thumb else a.storage_key),
                    media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
