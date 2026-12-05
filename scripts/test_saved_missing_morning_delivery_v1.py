"""Saved-only orchestration tests; private authority and network are explicit doubles."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import audit_saved_missing_morning_v1 as audit
import daily_runtime_delivery_v1 as native_delivery
import saved_missing_morning_delivery_v1 as subject
from saved_missing_morning_projection_v1 import RECEIPT_SCHEMA


class SavedOnlyDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.temp = self.root / "runner-temp"; self.temp.mkdir()
        self.workspace = self.root / "workspace"; self.workspace.mkdir()
        self.bundle = self.temp / subject.BUNDLE_NAME; self.bundle.mkdir(mode=0o700)
        self.state = self.bundle / "state"; (self.state / "rescue").mkdir(parents=True)
        self.source = self.bundle / "source"; self.source.mkdir()
        (self.source / "reference.py").write_text("# source fixture\n")
        (self.state / "retained-proof.json").write_text('{"unchanged":true}\n')
        self.cipher = self.root / "state.tgz.gpg"; self.cipher.write_bytes(b"explicit authenticated-cipher double")
        self.cipher_sha = subject.missing.file_sha(self.cipher)
        self.now = datetime.fromisoformat("2026-12-05T10:00:00+09:00")
        self.cert = {"schema": subject.missing.SCHEMA, "bootstrap_mode": subject.missing.MODE,
            "operational_date_jst": subject.DAY, "runtime_source_sha": subject.SOURCE,
            "immutable": True, "canonical_morning_promoted": False, "research_eligible": False,
            "same_day_results_used": False, "safety_margin_seconds": 300, "source_delta": [],
            "source_files": {"reference.py": "a" * 64}, "model_files": {"model": "b" * 64},
            "preserved_canonical_lock_files": {}, "parent_authority_sha256": "c" * 64}
        self.cert["authority_sha256"] = subject.digest(self.cert)
        (self.state / "rescue/boundary.json").write_bytes(subject.feed_bytes(self.cert))
        self.key = "20261205-01-05"
        self.proof = {"p3_snapshot_sha256": "1" * 64, "v4_snapshot_sha256": "2" * 64,
            "official_input_sha256": "3" * 64, "p3_locked_at_jst": "2026-12-05T09:46:20+09:00",
            "v4_locked_at_jst": "2026-12-05T09:46:10+09:00"}
        boundary = {k: v for k, v in self.cert.items()
            if k not in {"source_files", "model_files", "preserved_canonical_lock_files"}}
        boundary.update(schema="G11_SAME_DAY_RESCUE_BOUNDARY_V1", policy=subject.missing.SCHEMA,
            rescued_race_count=1, excluded_past_deadline_race_count=0)
        row = {"key": self.key, "deadline_jst": "2026-12-05T12:00:00+09:00",
            "formal_status": "EXCLUDED", "research_eligible": False, "practical_bets": ["1-2-3"],
            "p3_production_bets": ["1-2-3"], "production_points": 1, "axis": 1, "p3_head": 1,
            "p3_snapshot_sha256": self.proof["p3_snapshot_sha256"], "same_day_rescue_lock": self.proof,
            "abeken_shadow": {"morning": None, "live": None, "v53": {
                "morning": {"snapshot_sha256": self.proof["v4_snapshot_sha256"], "practical_bets": ["2-1-3"]},
                "live": None, "formal_use": False}}}
        self.feed = {"schema": "G11_PUBLIC_APP_FEED_V2", "status": "PASS", "stage": "MORNING",
            "operational_date_jst": subject.DAY, "generated_at_jst": self.now.isoformat(),
            "SNAPSHOT_CLASS": "SAME_DAY_RESCUE_BOUNDARY", "CANONICAL_MORNING_PROMOTED": False,
            "RESEARCH_ELIGIBLE_AS_MORNING": False, "MORNING_HISTORY_BACKFILL": False,
            "ACCOUNTING_CLASS": "TODAY_RESCUE", "counts": {"races": 1, "formal": 0, "research_samples": 0},
            "research_db": {"available": False}, "source": {"run_id": subject.FAILED_RUN,
                "github_sha": subject.SOURCE}, "same_day_rescue": boundary, "races": [row],
            "abeken": {"predictions_emitted": 0}}
        self.evidence = {"encrypted_file_sha256": self.cipher_sha, "fixture": "explicit authority double"}
        self.receipt = {"schema": RECEIPT_SCHEMA, "operational_date_jst": subject.DAY,
            "runtime_source_sha": subject.SOURCE, "source_run_id": subject.FAILED_RUN,
            "boundary_sha256": self.cert["authority_sha256"],
            "checkpoint_evidence_sha256": subject.digest(self.evidence),
            "feed_sha256": subject.missing.sha(subject.feed_bytes(self.feed)),
            "snapshot_inventory_sha256": "4" * 64,
            "projected_at_jst": self.now.isoformat(),
            "original_lock_evidence_sha256": subject.digest({self.key: self.proof}),
            "rescued_races": 1, "publication_safety_margin_seconds": subject.PUBLICATION_RESERVE_SECONDS,
            "generation_evidence_created": False, "prediction_recalculation": 0,
            "acquisition_executed": False, "normal_locks_written": 0, "research_writes": 0,
            "state_unchanged": True, "canonical_morning_promoted": False, "site_write": False}
        self.receipt["receipt_sha256"] = subject.digest(self.receipt)
        self.capsule = {"schema": subject.CAPSULE_SCHEMA, "feed": self.feed, "receipt": self.receipt,
            "checkpoint_evidence": self.evidence, "original_state_inventory_sha256": subject.tree_digest(self.state)}
        self.capsule_path = self.temp / "capsule.json"
        subject.exclusive(self.capsule_path, subject.feed_bytes(self.capsule))
        (self.bundle / "evidence.json").write_bytes(subject.feed_bytes(self.evidence))
        self.checked = {"certificate": self.cert, "rows": {
            self.key: {**self.proof, "deadline_jst": row["deadline_jst"]}}, "snapshot_inventory_sha256": "4" * 64}
        self.environment = {"GITHUB_REPOSITORY": subject.handoff.dispatcher.REPOSITORY,
            "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_ID": "9999999", "G11_MISSING_MORNING_SAVED": "true",
            "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": subject.SOURCE, "RUNNER_TEMP": str(self.temp),
            "G11_SAVED_PREPUBLICATION_FULL_READY": "true", "G11_SYNC_OIDC": "explicit network double"}
        self.patches = [patch.dict(os.environ, self.environment, clear=True),
            patch.object(subject, "AUDITED_CIPHER_SHA256", self.cipher_sha),
            patch.object(subject.missing, "clock", side_effect=lambda: self.now),
            patch.object(audit, "verified_saved", return_value=self.checked),
            patch.object(audit, "validate_checkpoint_evidence", return_value={}),
            patch.object(subject.missing, "verify_boundary", return_value=self.cert)]
        for item in self.patches:
            item.start(); self.addCleanup(item.stop)

    def restage_capsule(self):
        self.capsule_path.write_bytes(subject.feed_bytes(self.capsule))

    def stage(self):
        result = subject.stage(self.bundle, self.capsule_path, self.cipher, self.workspace)
        self.state, self.source = self.workspace / ".relay-state", self.workspace / ".g11-private"
        self.output = self.workspace / ".relay-output/feed.json"
        return result

    @contextmanager
    def in_workspace(self):
        before = Path.cwd()
        os.chdir(self.workspace)
        try:
            yield
        finally:
            os.chdir(before)

    def test_pending_actual_audit_pin_blocks_before_any_state_move(self):
        with patch.object(subject, "AUDITED_CIPHER_SHA256", "AUDIT_PENDING"):
            with self.assertRaisesRegex(RuntimeError, "ACTUAL_READ_ONLY_AUDIT_REQUIRED"):
                self.stage()
        self.assertTrue((self.bundle / "state").exists())
        self.assertFalse((self.workspace / ".relay-state").exists())

    def test_exact_manual_first_attempt_and_day_are_required(self):
        for key, value in (("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_EVENT_NAME", "schedule"),
                           ("GITHUB_REF", "refs/heads/other"), ("G11_MISSING_MORNING_SAVED", "false")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(RuntimeError, "EXPLICIT_FIRST_ATTEMPT_REQUIRED"):
                    subject.scope()
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(RuntimeError, "CURRENT_REVIEWED_DAY_REQUIRED"):
            subject.scope()

    def test_stage_preserves_original_bytes_and_writes_only_distinct_documents(self):
        before = subject.missing.inventory(self.state)
        result = self.stage()
        after = subject.missing.inventory(self.state)
        self.assertEqual(result["status"], "AUDITED_SAVED_PROJECTION_STAGED")
        self.assertEqual({k: v for k, v in after.items() if k not in subject.NEW_FILES}, before)
        self.assertEqual(set(after) - set(before), subject.NEW_FILES)
        self.assertFalse((self.state / "rescue/generation-evidence.json").exists())
        self.assertEqual(self.output.read_bytes(), subject.feed_bytes(self.feed))
        self.assertFalse((self.bundle / "source").exists())

    def test_modified_cipher_cannot_move_state(self):
        self.cipher.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "ACTUAL_CIPHER_READBACK"):
            self.stage()
        self.assertTrue(self.state.exists())

    def test_changed_saved_state_or_capsule_fails_before_move(self):
        (self.state / "retained-proof.json").write_text("changed")
        with self.assertRaisesRegex(RuntimeError, "CAPSULE_STATE_BINDING"):
            self.stage()

    def test_changed_feed_or_receipt_cannot_be_staged(self):
        self.feed["races"][0]["practical_bets"] = ["6-5-4"]
        self.restage_capsule()
        with self.assertRaisesRegex(RuntimeError, "PROJECTION_RECEIPT_BINDING"):
            self.stage()

    def test_existing_destination_or_public_capsule_is_rejected(self):
        self.capsule_path.chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, "PRIVATE_CAPSULE_REQUIRED"):
            self.stage()
        self.capsule_path.chmod(0o600)
        (self.workspace / ".relay-state").mkdir()
        with self.assertRaisesRegex(RuntimeError, "WORKSPACE_TARGET_EXISTS"):
            self.stage()

    def test_native_wire_projection_retains_all_saved_prediction_fields(self):
        expected = subject.wire_digest(self.feed)
        self.assertRegex(expected, r"^[a-f0-9]{64}$")
        self.stage()
        saved = subject.read_object(self.state / "rescue/saved-projection.json")
        self.assertEqual(saved["wire_payload_sha256"], expected)

    def test_no_publication_without_full_remote_checkpoint_readback(self):
        self.stage()
        with patch.dict(os.environ, {"G11_SAVED_PREPUBLICATION_FULL_READY": "false"}), \
                patch.object(native_delivery, "deliver") as transport:
            with self.assertRaisesRegex(RuntimeError, "EXACT_PREPUBLICATION_FULL_READBACK_REQUIRED"):
                subject.publish(self.state, self.source, self.output, subject.missing.SITE)
            transport.assert_not_called()

    def test_margin_is_rechecked_after_actual_absence_lookup(self):
        self.stage()
        with patch.object(subject.missing, "_parent", return_value=(None, None, {}, {})), \
                patch.object(subject.missing, "_confirm_site_absence", side_effect=lambda *_: setattr(
                    self, "now", datetime.fromisoformat("2026-12-05T11:59:01+09:00"))), \
                patch.object(native_delivery, "deliver") as transport:
            with self.assertRaisesRegex(RuntimeError, "PUBLICATION_MARGIN_EXPIRED"):
                subject.publish(self.state, self.source, self.output, subject.missing.SITE)
            transport.assert_not_called()

    def test_site_presence_error_propagates_without_transport(self):
        self.stage()
        with patch.object(subject.missing, "_parent", return_value=(None, None, {}, {})), \
                patch.object(subject.missing, "_confirm_site_absence", side_effect=RuntimeError("CURRENT_PUBLICATION_EXISTS")), \
                patch.object(native_delivery, "deliver") as transport:
            with self.assertRaisesRegex(RuntimeError, "CURRENT_PUBLICATION_EXISTS"):
                subject.publish(self.state, self.source, self.output, subject.missing.SITE)
            transport.assert_not_called()

    def test_real_transport_posts_once_with_exact_prechecked_wire_and_no_optional_inputs(self):
        self.stage()
        sent = []
        def post(arguments, **kwargs):
            self.assertEqual(arguments[:1], ["curl"])
            self.assertEqual(arguments[arguments.index("-X") + 1], "POST")
            data = Path(arguments[arguments.index("--data-binary") + 1][1:]).read_bytes()
            sent.append(data)
            Path(arguments[arguments.index("--output") + 1]).write_text(json.dumps({
                "status": "PASS", "payload_sha256": subject.missing.sha(data)}))
            return subprocess.CompletedProcess(arguments, 0, "200", "")
        def fetch(_url):
            data = sent[-1]
            return json.loads(data), {"x-g11-source-feed-sha256": subject.missing.sha(data),
                "x-g11-received-at": "2026-12-05T01:00:01Z"}, data
        with self.in_workspace(), patch.object(subject.missing, "_parent", return_value=(None, None, {}, {})), \
                patch.object(subject.missing, "_confirm_site_absence", return_value={}), \
                patch.object(native_delivery.subprocess, "run", side_effect=post), \
                patch.object(native_delivery.hot, "fetch", side_effect=fetch), \
                patch.object(native_delivery, "deliver", wraps=native_delivery.deliver) as native:
            result = subject.publish(self.state, self.source, self.output, subject.missing.SITE)
            self.assertEqual(result["status"], "SAVED_RESCUE_DELIVERY_VERIFIED")
            self.assertEqual(result["actual_received_at_jst"], "2026-12-05T10:00:01+09:00")
            self.assertEqual(len(sent), 1)
            self.assertEqual(native.call_args.kwargs, {"attempts": 1, "include_optional_inputs": False})
            self.assertEqual(subject.read_object(self.state / "rescue/saved-projection.json")["wire_payload_sha256"],
                             subject.missing.sha(sent[0]))
        self.assertFalse((self.state / "rescue/generation-evidence.json").exists())

    def test_server_time_must_exist_be_aware_and_precede_every_deadline(self):
        for value in (None, "2026-12-05T10:00:01", "2026-12-05T00:59:59Z", "2026-12-05T03:00:00Z"):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                subject.received_before_deadlines(self.feed, self.receipt, {"x-g11-received-at": value})

    def test_poststage_state_mutation_blocks_publication(self):
        self.stage()
        (self.state / "retained-proof.json").write_text("changed")
        with patch.object(native_delivery, "deliver") as transport:
            with self.assertRaisesRegex(RuntimeError, "SAVED_STATE_CHANGED"):
                subject.publish(self.state, self.source, self.output, subject.missing.SITE)
            transport.assert_not_called()


class SavedOnlyWorkflowTests(unittest.TestCase):
    def test_existing_workflow_has_explicit_separate_manual_lane_and_full_readbacks(self):
        import yaml
        root = Path(__file__).resolve().parents[1]
        workflow = yaml.safe_load((root / ".github/workflows/g11-free-runner.yml").read_text())
        event = workflow.get("on", workflow.get(True))
        self.assertIs(event["workflow_dispatch"]["inputs"]["missing_morning_saved"]["default"], False)
        ordinary = workflow["jobs"]["run-private-runtime"]
        self.assertIn("inputs.missing_morning_saved", ordinary["if"])
        lane = workflow["jobs"]["deliver-saved-missing-morning"]
        for required in ("workflow_dispatch", "refs/heads/main", "github.run_attempt == '1'",
                         "same-day-rescue", "2026-12-05", "!inputs.missing_morning_parent"):
            self.assertIn(required, lane["if"])
        self.assertEqual(lane["env"]["G11_MISSING_MORNING_RESCUE"], "true")
        steps = lane["steps"]
        readbacks = [s for s in steps if s.get("uses") == "./.github/actions/g11-publication-checkpoint"]
        self.assertEqual(len(readbacks), 2)
        run_text = "\n".join(s.get("run", "") for s in steps)
        self.assertNotIn("restore-keys", str(lane))
        self.assertNotIn("recovery.run", run_text)
        self.assertNotIn("publish_morning", run_text)
        self.assertIn('env -i PATH=/usr/bin:/bin', run_text)
        self.assertIn('> "$saved_capsule"', run_text)
        self.assertIn("saved-postdelivery.outputs.full-ready", str(steps))


if __name__ == "__main__":
    unittest.main()
