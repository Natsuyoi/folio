"""Isolated telemetry tests: no model, requests, credentials or source content."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from test_platform import app as _platform_app  # Shared test-only database environment.
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from app import observability as obs, security
from app.db import Base, DB, User, engine, uid


class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        Base.metadata.create_all(engine)
        obs.initialize()
        self.owner, self.other = uid(), uid()
        with DB.begin() as db:
            db.add_all([User(id=self.owner, name=uid(), password="test"),
                        User(id=self.other, name=uid(), password="test")])
        app = FastAPI()
        app.include_router(obs.router)
        self.client = TestClient(app)
        self.headers = {"Authorization": "Bearer " + security.issue(self.owner)}
        self.other_headers = {"Authorization": "Bearer " + security.issue(self.other)}
        self.trace = uid()

    def tearDown(self):
        self.client.close()
        with DB.begin() as db:
            db.execute(delete(obs.RunEvent).where(obs.RunEvent.owner.in_([self.owner, self.other])))
            db.execute(delete(User).where(User.id.in_([self.owner, self.other])))

    def record(self, kind, **kwargs):
        return obs.record(kind, owner=self.owner, trace_id=self.trace, **kwargs)

    def get(self, **params):
        response = self.client.get("/api/monitoring", headers=self.headers, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_context_vars_persist_and_reset(self):
        a, b = obs.owner.set(self.owner), obs.trace_id.set(self.trace)
        try:
            event_id = obs.record("tool", tool="library_stats", duration_ms=12)
        finally:
            obs.owner.reset(a)
            obs.trace_id.reset(b)
        with DB() as db:
            row = db.get(obs.RunEvent, event_id)
            self.assertEqual(row.owner, self.owner)
            self.assertEqual(row.trace_id, self.trace)
        self.assertIsNone(obs.record("tool"))
        self.assertEqual(self.get()["total_events"], 1)

    def test_safe_allowlist_drops_content_and_secrets(self):
        event_id = self.record("model", model="model-v1", data={
            "prompt": "SECRET_PROMPT", "completion": "SECRET_RESPONSE",
            "api_key": "SECRET_KEY", "headers": {"Authorization": "SECRET_HEADER"},
            "exception": "SECRET_ERROR", "usage": {"prompt_tokens": 5, "total_tokens": 8,
                                                      "completion_tokens": -1, "raw": "SECRET_RAW"},
            "hits": 2, "fallback": True, "error_code": "provider_error"})
        with DB() as db:
            row = db.get(obs.RunEvent, event_id)
            self.assertNotIn("SECRET", str(row.data))
            self.assertEqual(row.data["usage"], {"prompt_tokens": 5, "total_tokens": 8})
            self.assertEqual(row.data["hits"], 2)
        result = self.client.get(f"/api/monitoring/traces/{self.trace}", headers=self.headers)
        self.assertNotIn("SECRET", result.text)

    def test_owner_authentication_and_trace_isolation(self):
        self.record("tool", tool="list_documents")
        obs.record("model", owner=self.other, trace_id=self.trace, model="foreign")
        self.assertEqual(self.client.get("/api/monitoring").status_code, 401)
        self.assertEqual(self.get()["total_events"], 1)
        events = self.client.get(f"/api/monitoring/traces/{self.trace}", headers=self.headers).json()["events"]
        self.assertEqual(len(events), 1)
        self.assertNotIn("owner", events[0])
        private = uid()
        obs.record("tool", owner=self.other, trace_id=private)
        self.assertEqual(self.client.get(f"/api/monitoring/traces/{private}", headers=self.headers).status_code, 404)
        self.assertEqual(self.client.get("/api/monitoring/traces/missing", headers=self.headers).status_code, 404)

    def test_aggregation_real_usage_latency_and_success(self):
        self.record("model", model="a", duration_ms=10, data={"usage": {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10}})
        self.record("model_call", model="a", duration_ms=30)
        self.record("tool", tool="search_knowledge", duration_ms=20)
        self.record("tool_call", tool="search_knowledge", duration_ms=40, status="timeout")
        self.record("retrieval", data={"hits": 3})
        self.record("retrieval", data={"hits": 0})
        self.record("retrieval")  # Unknown is not a miss.
        self.record("fallback", status="fallback", data={"fallback": True})
        result = self.get()
        self.assertEqual(result["total_events"], 8)
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(result["usage"]["total_tokens"], {"total": 10, "samples": 1})
        self.assertEqual(result["latency"], {"samples": 4, "mean_ms": 25., "p50_ms": 25., "p95_ms": 38.5})
        self.assertEqual(result["tool_success"], {"successes": 1, "samples": 2, "rate": .5})
        self.assertEqual(result["retrieval"], {"events": 3, "samples": 2, "hits": 1, "hit_rate": .5})
        self.assertEqual(result["errors"], 1)
        self.assertEqual(result["fallbacks"], 1)
        self.assertIn("scope", result["definitions"])

    def test_empty_metrics_are_unknown_not_estimated(self):
        result = self.get()
        self.assertEqual(result["total_events"], 0)
        self.assertIsNone(result["usage"]["total_tokens"]["total"])
        self.assertIsNone(result["latency"]["mean_ms"])
        self.assertIsNone(result["tool_success"]["rate"])
        self.assertIsNone(result["retrieval"]["hit_rate"])
        self.record("model", data={"usage": {"total_tokens": 0}})
        self.assertEqual(self.get()["usage"]["total_tokens"], {"total": 0, "samples": 1})

    def test_time_model_tool_filters_and_utc(self):
        first = self.record("model", model="a", tool="search_knowledge")
        second = self.record("model", model="b")
        with DB.begin() as db:
            db.get(obs.RunEvent, first).created = "2026-01-01T00:00:00.000000+00:00"
            db.get(obs.RunEvent, second).created = "2026-02-01T00:00:00.000000+00:00"
        self.assertEqual(self.get(model="a")["total_events"], 1)
        self.assertEqual(self.get(tool="search_knowledge")["total_events"], 1)
        self.assertEqual(self.get(start="2026-01-01T08:00:00+08:00", end="2026-01-01T00:00:00Z")["total_events"], 1)
        self.assertEqual(self.get(model="a", tool="missing")["total_events"], 0)
        for params in ({"start": "2026-01-01T00:00:00"},
                       {"start": "2026-02-01T00:00:00Z", "end": "2026-01-01T00:00:00Z"}):
            self.assertEqual(self.client.get("/api/monitoring", headers=self.headers, params=params).status_code, 422)

    def test_invalid_measurements_and_logging_failure_do_not_break_runs(self):
        for value in (float("nan"), float("inf"), -2, True, "12"):
            event_id = self.record("model", duration_ms=value, data={"usage": {"total_tokens": True}, "hits": -1})
            with DB() as db:
                event = db.get(obs.RunEvent, event_id)
                self.assertIsNone(event.duration_ms)
                self.assertEqual(event.data, {})
        safe = self.record("tool", data={"error_code": {"message": "SECRET"}})
        with DB() as db:
            self.assertEqual(db.get(obs.RunEvent, safe).data, {})
        self.assertIsNone(self.record("unknown"))
        self.assertIsNone(self.record("tool", status="SECRET"))
        with patch.object(obs.DB, "begin", side_effect=RuntimeError("SECRET")):
            self.assertIsNone(self.record("tool"))

    def test_initialize_is_additive_and_idempotent(self):
        tables = set(Base.metadata.tables)
        obs.initialize()
        obs.initialize()
        self.assertEqual(set(Base.metadata.tables), tables)
        self.assertNotIn("run_events", Base.metadata.tables)
        self.assertEqual(set(obs.Base.metadata.tables), {"run_events"})
