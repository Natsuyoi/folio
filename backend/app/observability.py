"""Content-free, owner-scoped run telemetry; independent additive metadata.

Only numeric counters, booleans and enumerated error codes enter event data.
No prompts, completions, document text, headers, exception messages or keys.
"""
from contextvars import ContextVar
from datetime import datetime, timezone
import logging
import math
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Float, JSON, String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .db import DB, engine, now, uid
from .security import user_id

trace_id = ContextVar("folio_trace_id", default=None)
owner = ContextVar("folio_event_owner", default=None)
current_trace_id = trace_id
current_owner = owner
router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])
logger = logging.getLogger("folio.events")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}\Z", re.ASCII)
KINDS = {"model", "model_call", "tool", "tool_call", "retrieval", "error", "fallback", "run", "http"}
STATUSES = {"success", "error", "failed", "fallback", "timeout", "cancelled"}
ERROR_CODES = {"timeout", "provider_error", "query_failed", "invalid_input", "permission_denied",
               "not_found", "internal_error", "cancelled", "rate_limited", "unavailable",
               "retrieval_failed", "model_failed", "tool_failed", "unsupported_tool"}


class Base(DeclarativeBase):
    pass


class RunEvent(Base):
    __tablename__ = "run_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created: Mapped[str] = mapped_column(String(40), default=now, index=True)
    owner: Mapped[str] = mapped_column(String(100), index=True)
    trace_id: Mapped[str | None] = mapped_column(String(100), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str | None] = mapped_column(String(100), index=True)
    tool: Mapped[str | None] = mapped_column(String(100), index=True)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


def initialize():
    Base.metadata.create_all(engine)


def _identifier(value):
    return value if isinstance(value, str) and _IDENTIFIER.fullmatch(value) else None


def _counter(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


def _safe_data(data):
    result = {}
    if not isinstance(data, dict):
        return result
    for key in ("hits", "retrieval_hits", "attempt", "documents", "chunks", "http_status"):
        value = _counter(data.get(key))
        if value is not None:
            result[key] = value
    for key in ("fallback", "cache_hit", "hit"):
        if type(data.get(key)) is bool:
            result[key] = data[key]
    if isinstance(data.get("error_code"), str) and data["error_code"] in ERROR_CODES:
        result["error_code"] = data["error_code"]
    usage = data.get("usage")
    if isinstance(usage, dict):
        clean = {k: value for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                 if (value := _counter(usage.get(k))) is not None}
        if clean:
            result["usage"] = clean
    return result


def record(kind, owner=None, trace_id=None, model=None, tool=None,
           duration_ms=None, status="success", data=None):
    """Best-effort insert; return event ID or None. Telemetry must not break runs.

    Explicit owner/trace override the context vars. Missing owner drops the event;
    this prevents anonymous events from becoming visible to arbitrary users.
    """
    event_owner = _identifier(owner if owner is not None else current_owner.get())
    if not event_owner or kind not in KINDS or status not in STATUSES:
        return None
    duration = (float(duration_ms) if type(duration_ms) in (int, float)
                and math.isfinite(duration_ms) and 0 <= duration_ms <= 86_400_000 else None)
    try:
        with DB.begin() as db:
            event = RunEvent(owner=event_owner,
                trace_id=_identifier(trace_id if trace_id is not None else current_trace_id.get()),
                kind=kind, model=_identifier(model), tool=_identifier(tool),
                duration_ms=duration, status=status, data=_safe_data(data))
            db.add(event)
            db.flush()
            event_id = event.id
        # Never log exception details or raw call arguments.
        logger.info("run_event persisted", extra={"event_id": event_id, "event_kind": kind, "event_status": status})
        return event_id
    except Exception:
        logger.warning("run_event persistence failed")
        return None


def _time(value):
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(422, "时间筛选必须包含时区。")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    index = (len(values) - 1) * fraction
    lower, upper = math.floor(index), math.ceil(index)
    return round(values[lower] + (values[upper] - values[lower]) * (index - lower), 3)


def _latency(events):
    values = [e.duration_ms for e in events if e.duration_ms is not None]
    return dict(samples=len(values), mean_ms=round(sum(values) / len(values), 3) if values else None,
                p50_ms=_percentile(values, .5), p95_ms=_percentile(values, .95))


def _event(e):
    return dict(id=e.id, created=e.created, trace_id=e.trace_id, kind=e.kind, model=e.model,
                tool=e.tool, duration_ms=e.duration_ms, status=e.status, data=e.data)


@router.get("")
def monitoring(start: datetime | None = None, end: datetime | None = None,
               model: str | None = Query(None, max_length=100),
               tool: str | None = Query(None, max_length=100),
               owner: str = Depends(user_id)):
    start_time, end_time = _time(start), _time(end)
    if start_time and end_time and start_time > end_time:
        raise HTTPException(422, "开始时间不得晚于结束时间。")
    stmt = select(RunEvent).where(RunEvent.owner == owner)
    if start_time:
        stmt = stmt.where(RunEvent.created >= start_time)
    if end_time:
        stmt = stmt.where(RunEvent.created <= end_time)
    if model is not None:
        stmt = stmt.where(RunEvent.model == model)
    if tool is not None:
        stmt = stmt.where(RunEvent.tool == tool)
    with DB() as db:
        events = db.scalars(stmt.order_by(RunEvent.created, RunEvent.id)).all()
        models = [e for e in events if e.kind in ("model", "model_call")]
        tools = [e for e in events if e.kind in ("tool", "tool_call")]
        retrievals = [e for e in events if e.kind == "retrieval"]
        known_hits = [(e.data.get("hits", e.data.get("retrieval_hits")), e.data.get("hit")) for e in retrievals]
        known_hits = [(n, hit) for n, hit in known_hits if n is not None or hit is not None]
        hits = sum((n > 0) if n is not None else hit for n, hit in known_hits)
        usage = {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            values = [e.data["usage"][key] for e in models if key in e.data.get("usage", {})]
            usage[key] = dict(total=sum(values) if values else None, samples=len(values))
        successes = sum(e.status == "success" for e in tools)
        errors = sum(e.status in ("error", "failed", "timeout") or e.kind == "error" for e in events)
        fallbacks = sum(e.status == "fallback" or e.kind == "fallback" or e.data.get("fallback") is True for e in events)
        return dict(total_events=len(events), model_calls=len(models), tool_calls=len(tools), usage=usage,
                    latency=_latency(events), model_latency=_latency(models), tool_latency=_latency(tools),
                    tool_success=dict(successes=successes, samples=len(tools),
                                      rate=successes / len(tools) if tools else None),
                    retrieval=dict(events=len(retrievals), samples=len(known_hits), hits=hits,
                                   hit_rate=hits / len(known_hits) if known_hits else None),
                    errors=errors, fallbacks=fallbacks,
                    filters=dict(start=start_time, end=end_time, model=model, tool=tool),
                    definitions={
                        "scope": "All persisted events for authenticated owner matching every filter; inclusive UTC time bounds; no sampling or truncation.",
                        "latency": "Only events with finite nonnegative duration_ms; linear interpolated percentiles on sorted samples; all statuses included.",
                        "usage": "Model/model_call events only; each token field summed only when explicitly supplied; absent fields are null, never estimated or inferred.",
                        "tool_success": "Success tool/tool_call events divided by all filtered tool/tool_call events, including failures, timeouts and cancellations.",
                        "retrieval": "Retrieval events with explicit hits/retrieval_hits or hit; hit means count > 0 or hit=true. Missing counters excluded, not treated as misses.",
                        "errors": "Events with error/failed/timeout status or error kind, counted once per event.",
                        "fallbacks": "Events with fallback kind/status or data.fallback=true, counted once per event; events are not unique runs."})


@router.get("/runs")
def recent_runs(owner: str = Depends(user_id), limit: int = Query(30, ge=1, le=100)):
    with DB() as db:
        rows = db.scalars(select(RunEvent).where(RunEvent.owner == owner, RunEvent.kind == "run")
                          .order_by(RunEvent.created.desc(), RunEvent.id.desc()).limit(limit)).all()
        return {"runs": [_event(row) for row in rows]}


@router.get("/traces/{id}")
def trace(id: str, owner: str = Depends(user_id)):
    if not _identifier(id):
        raise HTTPException(404, "运行记录不存在。")
    with DB() as db:
        events = db.scalars(select(RunEvent).where(RunEvent.owner == owner, RunEvent.trace_id == id)
                            .order_by(RunEvent.created, RunEvent.id).limit(501)).all()
        if not events:
            raise HTTPException(404, "运行记录不存在。")
        return dict(trace_id=id, events=[_event(e) for e in events[:500]],
                    truncated=len(events) > 500, limit=500,
                    scope="Authenticated owner's persisted events for this trace, chronological first 500; no request or model content stored.")
