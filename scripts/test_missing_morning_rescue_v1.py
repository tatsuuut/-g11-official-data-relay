"""Failure boundaries for the isolated missing-MORNING parent adapter.

These tests do not claim live publication or real-source NIGHT acceptance. The
integrated runner still must execute the retained authority verifier and Site
readback against the authenticated production checkpoint.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import missing_morning_rescue_v1 as recovery


DAY = "2026-12-05"
PREVIOUS = "2026-12-04"
NOW = datetime.fromisoformat("2026-12-05T09:00:00+09:00")
SOURCE = recovery.INITIAL_APPROVED_SOURCE_SHA


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def sign(value, field="authority_sha256"):
    value = dict(value)
    value.pop(field, None)
    value[field] = recovery.sha(recovery.canonical(value))
    return value


class ParentBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state = Path(self.temporary.name)
        save(self.state / "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
        self.addCleanup(patch.stopall)
        patch.object(recovery, "clock", return_value=NOW).start()
        patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "true",
                   "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": SOURCE}).start()
        self.owner = {
            "authority_sha256": "b" * 64, "runtime_source_sha": SOURCE,
            "source_files": {"g11/one.py": "c" * 64},
            "model_files": {"g11/true-ai-models/model.bin": "d" * 64},
            "model_set_sha256": "e" * 64,
            **{k: {"source_sha": SOURCE} for k in ("p3", "abeken_v53", "wild", "true_ai")},
        }
        self.proof = {"parent_operational_date_jst": PREVIOUS,
                      "parent_authority_sha256": self.owner["authority_sha256"],
                      "parent_night_checkpoint_sha256": "f" * 64,
                      "parent_night_feed_sha256": "6" * 64,
                      "parent_night_receipt_sha256": "1" * 64,
                      "provenance_sha256": "2" * 64}
        self.daily = types.SimpleNamespace(model_inventory=lambda _: self.owner["model_files"])

    def parent(self):
        return patch.object(recovery, "_parent", return_value=(self.state, self.daily, self.owner, self.proof))

    def certificate(self):
        return sign({
            **{k: v for k, v in self.owner.items() if k != "authority_sha256"},
            **{k: v for k, v in self.proof.items() if k != "provenance_sha256"},
            "parent_provenance_sha256": self.proof["provenance_sha256"],
            "bootstrap_mode": recovery.MODE, "schema": recovery.SCHEMA,
            "operational_date_jst": DAY, "created_at_jst": NOW.isoformat(),
            "immutable": True, "canonical_morning_promoted": False,
            "research_eligible": False, "same_day_results_used": False,
            "safety_margin_seconds": 300, "source_delta": [],
            "preserved_canonical_lock_files": {},
            "public_absence_evidence": {"schema": "G11_EXPLICIT_DAY_FEED_ABSENCE_V1",
                "operational_date_jst": DAY, "status": 404,
                "parent_feed_sha256": "5" * 64, "observed_at_jst": NOW.isoformat()},
        })

    def test_existing_formal_authority_cannot_be_replaced(self):
        save(self.state / "daily-runtime" / DAY / "authority.json", {"original": True})
        before = recovery.inventory(self.state)
        with self.parent(), self.assertRaisesRegex(RuntimeError, "CURRENT_AUTHORITY"):
            recovery.verify_parent(self.state, DAY)
        self.assertEqual(recovery.inventory(self.state), before)

    def test_partial_current_authority_is_also_a_conflict(self):
        (self.state / "daily-runtime" / DAY).mkdir(parents=True)
        with self.parent(), self.assertRaisesRegex(RuntimeError, "PARTIAL_AUTHORITY"):
            recovery.verify_parent(self.state, DAY)

    def test_any_current_canonical_snapshot_blocks_initialization(self):
        save(self.state / "store/snapshots/morning/official-day-input.json", {"untouched": True})
        before = recovery.inventory(self.state)
        with self.parent(), self.assertRaisesRegex(RuntimeError, "CURRENT_CANONICAL_LOCK"):
            recovery.verify_parent(self.state, DAY)
        self.assertEqual(recovery.inventory(self.state), before)

    def test_current_dated_sidecar_also_blocks_initialization(self):
        save(self.state / "store/g11/wild-pack-oos/pre_race" / DAY / "race.json", {})
        with self.parent(), self.assertRaisesRegex(RuntimeError, "CURRENT_DATED_STATE"):
            recovery.verify_parent(self.state, DAY)

    def test_valid_nonformal_parent_does_not_create_current_authority(self):
        before = recovery.inventory(self.state)
        with self.parent():
            self.assertEqual(recovery.verify_parent(self.state, DAY, self.certificate()), self.owner)
        self.assertEqual(recovery.inventory(self.state), before)
        self.assertFalse((self.state / "daily-runtime" / DAY).exists())

    def test_rehashed_source_change_is_still_rejected(self):
        cert = self.certificate()
        cert["runtime_source_sha"] = "3" * 40
        with self.parent(), self.assertRaisesRegex(RuntimeError, "PINNED_RUNTIME_CHANGED"):
            recovery.verify_parent(self.state, DAY, sign(cert))

    def test_rehashed_model_change_is_still_rejected(self):
        cert = self.certificate()
        cert["model_files"] = {"g11/true-ai-models/model.bin": "4" * 64}
        with self.parent(), self.assertRaisesRegex(RuntimeError, "PINNED_RUNTIME_CHANGED"):
            recovery.verify_parent(self.state, DAY, sign(cert))

    def test_parent_day_must_be_the_previous_day(self):
        cert = self.certificate()
        cert["parent_operational_date_jst"] = "2026-12-03"
        with self.parent(), self.assertRaisesRegex(RuntimeError, "PARENT_BINDING"):
            recovery.verify_parent(self.state, DAY, sign(cert))

    def test_no_formal_or_research_promotion_even_with_new_hash(self):
        for flag in ("canonical_morning_promoted", "research_eligible", "same_day_results_used"):
            with self.subTest(flag=flag):
                cert = self.certificate()
                cert[flag] = True
                with self.parent(), self.assertRaisesRegex(RuntimeError, "NONFORMAL_RESCUE_BOUNDARY"):
                    recovery.verify_parent(self.state, DAY, sign(cert))

    def test_future_or_backdated_creation_is_rejected(self):
        for instant in ("2026-12-05T09:01:00+09:00", "2026-12-05T07:59:59+09:00"):
            with self.subTest(instant=instant):
                cert = self.certificate()
                cert["created_at_jst"] = instant
                with self.parent(), self.assertRaisesRegex(RuntimeError, "ACTUAL_CREATION_TIME"):
                    recovery.verify_parent(self.state, DAY, sign(cert))

    def test_parent_retained_bytes_must_not_change(self):
        root = self.state / recovery.PARENT_ROOT / PREVIOUS
        save(root / "locked.json", {"original": True})
        proof = sign({"schema": recovery.PARENT_SCHEMA, "operational_date_jst": DAY,
                      "parent_operational_date_jst": PREVIOUS, "immutable": True,
                      "runtime_source_sha": SOURCE, "created_at_jst": NOW.isoformat(),
                      "base_checkpoint_key": "g11-state-v4-published-2026-12-04-123",
                      "files": recovery.inventory(root)}, "provenance_sha256")
        save(root / "provenance.json", proof)
        save(root / "locked.json", {"original": False})
        with self.assertRaisesRegex(RuntimeError, "RETAINED_PARENT_CHANGED"):
            recovery._parent(self.state, DAY)

    def test_hash_cache_detects_same_length_rewrite_even_if_mtime_restored(self):
        path = self.state / "lock.bin"
        path.write_bytes(b"original")
        original_stat = path.stat()
        first = recovery.file_sha(path)
        path.write_bytes(b"mutated!")
        os.utime(path, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        self.assertNotEqual(recovery.file_sha(path), first)

    def test_rehashed_certificate_without_absence_proof_is_rejected(self):
        cert = self.certificate()
        cert.pop("public_absence_evidence")
        with self.parent(), self.assertRaisesRegex(RuntimeError, "PUBLIC_ABSENCE_EVIDENCE"):
            recovery.verify_parent(self.state, DAY, sign(cert))

    def test_wrong_cache_cannot_be_used_as_previous_night(self):
        before = recovery.inventory(self.state)
        with self.assertRaisesRegex(RuntimeError, "EXACT_PREVIOUS_PUBLISHED_CACHE"):
            recovery.preserve_previous_night(self.state, DAY, "g11-state-v4-published-2026-12-03-123", SOURCE)
        self.assertEqual(recovery.inventory(self.state), before)

    def test_future_initial_day_and_unreviewed_source_are_not_enabled(self):
        with self.assertRaisesRegex(RuntimeError, "INITIAL_DAY_NOT_AUTHORIZED"):
            recovery.initial_enabled("2026-12-06")
        with patch.dict(os.environ, {"G11_MISSING_MORNING_APPROVED_SOURCE_SHA": "a" * 40}):
            with self.assertRaisesRegex(RuntimeError, "INITIAL_SOURCE_NOT_AUTHORIZED"):
                recovery.initial_enabled(DAY)

    def test_new_parent_requires_explicit_opt_in(self):
        with patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "false"}):
            self.assertFalse(recovery.initial_enabled(DAY))
            with self.assertRaisesRegex(RuntimeError, "EXPLICIT_INITIAL_ADMISSION_REQUIRED"):
                recovery.preserve_previous_night(self.state, DAY,
                    "g11-state-v4-published-2026-12-04-123", SOURCE)

    def capacity_fixture(self):
        """Synthetic verified-parent result for testing copy admission only."""
        save(self.state / "relay-state.json", {"OPERATIONAL_DATE_JST": PREVIOUS,
                                               "MORNING_COMPLETE": True})
        name = next(iter(self.owner["model_files"]))
        model = self.state / "store" / name
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"synthetic-model" * 100)
        self.owner["model_files"][name] = recovery.file_sha(model)
        self.daily.source_inventory = lambda _: self.owner["source_files"]
        self.daily.immutable = lambda path, data: path.write_bytes(data)
        self.daily.verify_locks = lambda *_args, **_kwargs: {}
        required = {"relay-state.json", "store/" + name}
        result = (self.daily, self.owner,
                  {"checkpoint_sha256": "a" * 64, "feed_sha256": "b" * 64},
                  {"receipt_sha256": "c" * 64}, required)
        return name, model, result

    def test_insufficient_capacity_stops_both_new_copy_paths_without_writes(self):
        _, _, verified = self.capacity_fixture()
        before = recovery.inventory(self.state)
        with patch.object(recovery, "_verified_night", return_value=verified), \
                patch.object(recovery.shutil, "disk_usage", return_value=types.SimpleNamespace(free=0)), \
                patch.object(recovery.shutil, "copy2") as copy:
            with self.assertRaisesRegex(RuntimeError, "INSUFFICIENT_COPY_SPACE"):
                recovery.preserve_previous_night(self.state, DAY,
                    "g11-state-v4-published-2026-12-04-123", SOURCE)
            copy.assert_not_called()
        self.assertEqual(recovery.inventory(self.state), before)
        self.assertFalse((self.state / recovery.PARENT_ROOT).exists())

        save(self.state / "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
        before = recovery.inventory(self.state)
        with self.parent(), \
                patch.object(recovery.shutil, "disk_usage", return_value=types.SimpleNamespace(free=0)), \
                patch.object(recovery.shutil, "copy2") as copy, \
                patch.object(recovery, "_confirm_site_absence") as site:
            with self.assertRaisesRegex(RuntimeError, "INSUFFICIENT_COPY_SPACE"):
                recovery.freeze(self.state, DAY, SOURCE, self.state / "source")
            copy.assert_not_called()
            site.assert_not_called()
        self.assertEqual(recovery.inventory(self.state), before)
        self.assertFalse((self.state / "rescue").exists())

    def test_sufficient_capacity_preserves_independent_copy_and_reports_actual_bytes(self):
        name, model, verified = self.capacity_fixture()
        before = recovery.inventory(self.state)
        model_bytes = len(model.read_bytes())
        required_bytes = model_bytes + len((self.state / "relay-state.json").read_bytes())
        with patch.object(recovery, "_verified_night", return_value=verified), \
                patch.object(recovery.shutil, "disk_usage", return_value=types.SimpleNamespace(free=1024**3)):
            audit = recovery.audit_previous_night(self.state, PREVIOUS, SOURCE)
            self.assertEqual(audit["model_bytes"], model_bytes)
            self.assertEqual(audit["required_bytes"], required_bytes)
            self.assertEqual(recovery.inventory(self.state), before)
            proof = recovery.preserve_previous_night(self.state, DAY,
                "g11-state-v4-published-2026-12-04-123", SOURCE)
        retained = self.state / recovery.PARENT_ROOT / PREVIOUS
        copied_model = retained / "store" / name
        self.assertEqual(copied_model.read_bytes(), model.read_bytes())
        self.assertNotEqual(copied_model.stat().st_ino, model.stat().st_ino)
        self.assertEqual({key: recovery.file_sha(self.state / key) for key in before}, before)
        self.assertEqual(proof["files"], before)

    def test_day_rollover_only_applies_to_existing_night_continuation(self):
        later = datetime.fromisoformat("2026-12-06T01:00:00+09:00")
        with patch.object(recovery, "clock", return_value=later):
            with self.assertRaisesRegex(RuntimeError, "CURRENT_DAY_ONLY"):
                recovery.current_day(DAY)
            self.assertEqual(recovery.current_day(DAY, allow_night_rollover=True), later)
        with patch.object(recovery, "clock", return_value=datetime.fromisoformat("2026-12-06T02:00:00+09:00")):
            with self.assertRaisesRegex(RuntimeError, "CURRENT_DAY_ONLY"):
                recovery.current_day(DAY, allow_night_rollover=True)

    def test_unknown403_is_not_absence(self):
        feed = {"operational_date_jst": PREVIOUS, "stage": "NIGHT", "status": "PASS",
                "daily_runtime": self.owner,
                "transport": {"canonical_feed_sha256": self.proof["parent_night_feed_sha256"]}}
        with patch("predeadline_watchdog_v1._get", side_effect=[feed, HTTPError("url", 403, "blocked", {}, None)]):
            with self.assertRaisesRegex(RuntimeError, "DAY_ABSENCE_UNVERIFIED"):
                recovery._confirm_site_absence(recovery.SITE, DAY, self.owner, self.proof)

    def test_existing_publication_is_not_absence(self):
        feed = {"operational_date_jst": PREVIOUS, "stage": "NIGHT", "status": "PASS",
                "daily_runtime": self.owner,
                "transport": {"canonical_feed_sha256": self.proof["parent_night_feed_sha256"]}}
        with patch("predeadline_watchdog_v1._get", side_effect=[feed, {"operational_date_jst": DAY}]):
            with self.assertRaisesRegex(RuntimeError, "CURRENT_PUBLICATION_EXISTS"):
                recovery._confirm_site_absence(recovery.SITE, DAY, self.owner, self.proof)

    def test_explicit404_with_verified_previous_night_is_accepted(self):
        feed = {"operational_date_jst": PREVIOUS, "stage": "NIGHT", "status": "PASS",
                "daily_runtime": self.owner,
                "transport": {"canonical_feed_sha256": self.proof["parent_night_feed_sha256"]}}
        with patch("predeadline_watchdog_v1._get", side_effect=[feed, HTTPError("url", 404, "absent", {}, None)]):
            proof = recovery._confirm_site_absence(recovery.SITE, DAY, self.owner, self.proof)
        self.assertEqual(proof["status"], 404)
        self.assertEqual(proof["observed_at_jst"], NOW.isoformat())

    def test_same_authority_with_different_canonical_night_feed_is_rejected(self):
        feed = {"operational_date_jst": PREVIOUS, "stage": "NIGHT", "status": "PASS",
                "daily_runtime": self.owner,
                "transport": {"canonical_feed_sha256": "7" * 64}}
        with patch("predeadline_watchdog_v1._get", return_value=feed):
            with self.assertRaisesRegex(RuntimeError, "SITE_PARENT_NIGHT_BINDING"):
                recovery._confirm_site_absence(recovery.SITE, DAY, self.owner, self.proof)


class ClockEnvironmentTest(unittest.TestCase):
    def test_production_clock_override_is_rejected(self):
        with patch.dict(os.environ, {"G11_RELAY_NOW_JST": "2026-12-05T07:00:00+09:00"}):
            with self.assertRaisesRegex(RuntimeError, "CLOCK_OVERRIDE_PROHIBITED"):
                recovery.clock()


if __name__ == "__main__":
    unittest.main()
