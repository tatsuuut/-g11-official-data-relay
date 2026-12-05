"""The first LIVE handoff requires the saved initial rescue and its exact Site readback."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import missing_morning_handoff_v1 as handoff

DAY = "2026-12-05"
SOURCE = "d82ac5fc8aa785fdc68465f8264948113dc52c5a"


class MissingMorningHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        (self.state / "rescue").mkdir()
        self.cert = {"schema": handoff.missing.SCHEMA, "bootstrap_mode": handoff.missing.MODE,
            "operational_date_jst": DAY, "runtime_source_sha": SOURCE, "authority_sha256": "a" * 64,
            "immutable": True, "canonical_morning_promoted": False, "research_eligible": False,
            "same_day_results_used": False, "safety_margin_seconds": 300, "source_delta": [],
            "preserved_canonical_lock_files": {}, "source_files": {"private.py": "c" * 64},
            "model_files": {"model": "d" * 64}, "parent_authority_sha256": "e" * 64}
        boundary = {key: value for key, value in self.cert.items()
                    if key not in {"source_files", "model_files", "preserved_canonical_lock_files"}}
        boundary.update(schema="G11_SAME_DAY_RESCUE_BOUNDARY_V1", policy=handoff.missing.SCHEMA,
                        rescued_race_count=1)
        self.feed = {"status": "PASS", "stage": "MORNING", "operational_date_jst": DAY,
            "SNAPSHOT_CLASS": "SAME_DAY_RESCUE_BOUNDARY", "CANONICAL_MORNING_PROMOTED": False,
            "RESEARCH_ELIGIBLE_AS_MORNING": False, "MORNING_HISTORY_BACKFILL": False,
            "counts": {"races": 1, "formal": 0, "research_samples": 0}, "same_day_rescue": boundary,
            "source": {"github_sha": SOURCE}, "races": [{"key": "20261205-01-01",
                "formal_status": "EXCLUDED", "research_eligible": False}]}
        self.receipt = {"schema": "G11_SAME_DAY_RESCUE_DELIVERY_V1", "status": "PASS",
            "operational_date_jst": DAY, "site_get_readback": "PASS", "authority_sha256": "a" * 64,
            "rescued_race_count": 1, "site_payload_sha256": "f" * 64}
        self.save("boundary.json", self.cert); self.save("feed.json", self.feed); self.save("delivery.json", self.receipt)
        self.env = patch.dict(os.environ, {"GITHUB_REPOSITORY": handoff.dispatcher.REPOSITORY,
            "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_ID": "1234", "GITHUB_RUN_NUMBER": "56",
            "GH_TOKEN": "fixture-only"}, clear=True)
        self.env.start(); self.addCleanup(self.env.stop)

    def save(self, name, value):
        (self.state / "rescue" / name).write_text(json.dumps(value))

    def exercise(self, *, current=None, headers=None, result=None, enabled=True, fetch_error=None):
        with patch.object(handoff.missing, "initial_enabled", return_value=enabled), \
                patch.object(handoff.missing, "verify_boundary", return_value=deepcopy(self.cert)) as verify, \
                patch.object(handoff.hot, "fetch", side_effect=fetch_error,
                    return_value=(deepcopy(self.feed if current is None else current),
                    {"x-g11-source-feed-sha256": "f" * 64} if headers is None else headers, b"verified-transport-double")) as fetch, \
                patch.object(handoff.dispatcher, "Client", return_value="existing-client") as client, \
                patch.object(handoff.dispatcher, "dispatch", return_value=result or {"status": "DISPATCH_ACCEPTED"}) as dispatch:
            outcome = handoff.handoff(self.state, DAY, handoff.missing.SITE)
        return outcome, verify, fetch, client, dispatch

    def assert_held(self, **kwargs):
        result, verify, fetch, client, dispatch = self.exercise(**kwargs)
        self.assertEqual(result["status"], "HELD")
        client.assert_not_called(); dispatch.assert_not_called()
        return result, verify, fetch

    def test_verified_initial_publication_uses_existing_bootstrap_without_state_writes(self):
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.state / "rescue").iterdir()}
        result, verify, fetch, client, dispatch = self.exercise()
        self.assertEqual(result, {"status": "DISPATCH_ACCEPTED"})
        verify.assert_called_once_with(self.state / "rescue", DAY)
        fetch.assert_called_once_with(handoff.missing.SITE + "/api/g11-feed?date=" + DAY)
        client.assert_called_once_with("fixture-only")
        dispatch.assert_called_once_with("existing-client", DAY, 1234, 56, "bootstrap")
        self.assertEqual({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.state / "rescue").iterdir()}, before)

    def test_existing_active_run_and_ambiguity_outcomes_are_preserved(self):
        for status in ("EXISTING_ACTIVE", "ACCEPTED_AFTER_AMBIGUOUS_RESPONSE"):
            expected = {"status": status, "run_id": 999, "attempts": 0}
            with self.subTest(status=status):
                result, _, _, _, dispatch = self.exercise(result=expected)
                self.assertEqual(result, expected); dispatch.assert_called_once()

    def test_missing_or_wrong_typed_boundary_does_not_read_site(self):
        path = self.state / "rescue/boundary.json"
        path.unlink()
        _, verify, fetch = self.assert_held()
        verify.assert_not_called(); fetch.assert_not_called()
        self.save("boundary.json", {**self.cert, "bootstrap_mode": "OTHER"})
        _, verify, fetch = self.assert_held()
        verify.assert_not_called(); fetch.assert_not_called()

    def test_missing_or_failed_initial_receipt_never_dispatches_or_reads_site(self):
        (self.state / "rescue/delivery.json").unlink()
        _, _, fetch = self.assert_held(); fetch.assert_not_called()
        for field, value in (("status", "HELD"), ("site_get_readback", "PENDING"),
                             ("authority_sha256", "b" * 64), ("operational_date_jst", "2026-12-04"),
                             ("schema", "G11_DELAYED_LIVE_DELIVERY_V1"), ("rescued_race_count", 2)):
            with self.subTest(field=field):
                self.save("delivery.json", {**self.receipt, field: value})
                _, _, fetch = self.assert_held(); fetch.assert_not_called()

    def test_different_payload_or_boundary_on_site_cannot_start_live(self):
        _, _, fetch = self.assert_held(headers={"x-g11-source-feed-sha256": "0" * 64})
        fetch.assert_called_once()
        current = deepcopy(self.feed); current["same_day_rescue"]["parent_authority_sha256"] = "b" * 64
        self.assert_held(current=current)
        current = deepcopy(self.feed); current["same_day_rescue"]["rescued_race_count"] = 2
        self.assert_held(current=current)

    def test_canonical_promoted_research_or_wrong_day_feed_is_rejected(self):
        for field, value in (("daily_runtime", {"immutable": True}), ("stage", "NIGHT"),
                             ("operational_date_jst", "2026-12-04"), ("CANONICAL_MORNING_PROMOTED", True),
                             ("RESEARCH_ELIGIBLE_AS_MORNING", True), ("MORNING_HISTORY_BACKFILL", True)):
            with self.subTest(field=field):
                self.assert_held(current={**self.feed, field: value})
        current = deepcopy(self.feed); current["counts"]["formal"] = 1
        self.assert_held(current=current)
        current = deepcopy(self.feed); current["races"][0]["research_eligible"] = True
        self.assert_held(current=current)

    def test_missing_saved_initial_feed_or_current_source_mismatch_is_held(self):
        (self.state / "rescue/feed.json").unlink()
        _, _, fetch = self.assert_held(); fetch.assert_not_called()
        self.save("feed.json", self.feed)
        self.assert_held(current={**self.feed, "source": {"github_sha": "b" * 40}})

    def test_readback_timeout_and_parent_verification_error_cannot_dispatch(self):
        with patch.object(handoff.missing, "initial_enabled", return_value=True), \
                patch.object(handoff.missing, "verify_boundary", return_value=self.cert), \
                patch.object(handoff.hot, "fetch", side_effect=TimeoutError("unknown publication")), \
                patch.object(handoff.dispatcher, "dispatch") as dispatch:
            with self.assertRaises(TimeoutError):
                handoff.handoff(self.state, DAY, handoff.missing.SITE)
            dispatch.assert_not_called()
        with patch.object(handoff.missing, "initial_enabled", return_value=True), \
                patch.object(handoff.missing, "verify_boundary", side_effect=RuntimeError("PARENT_NIGHT_NOT_COMPLETED")), \
                patch.object(handoff.hot, "fetch") as fetch, patch.object(handoff.dispatcher, "dispatch") as dispatch:
            with self.assertRaisesRegex(RuntimeError, "PARENT_NIGHT_NOT_COMPLETED"):
                handoff.handoff(self.state, DAY, handoff.missing.SITE)
        fetch.assert_not_called(); dispatch.assert_not_called()

    def test_noninitial_context_and_disabled_admission_cannot_dispatch(self):
        for change in ({"GITHUB_REF": "refs/heads/other"}, {"GITHUB_EVENT_NAME": "schedule"},
                       {"GITHUB_RUN_ATTEMPT": "2"}):
            with self.subTest(change=change), patch.dict(os.environ, change):
                _, verify, fetch = self.assert_held()
                verify.assert_not_called(); fetch.assert_not_called()
        _, verify, fetch = self.assert_held(enabled=False)
        verify.assert_not_called(); fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
