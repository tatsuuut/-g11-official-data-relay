"""Native retained-boundary and real authenticated complete-state delta tests.

The retained authority, parent NIGHT, source archive, store initializer and
boundary verifier are real externally hash-verified d82 implementations. The
two race forecasts and Site responses are explicit synthetic transport inputs;
no collector, scorer, network request or Site write is performed.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import compact_publication_checkpoint_v1 as ordinary
import encrypt_runtime_state_v1 as checkpoint
from extract_runtime_state_v1 import extract_complete_state
import hot_delta_transport_v1 as hot
import missing_morning_rescue_v1 as missing
import rescue_compact_checkpoint_v1 as compact
import saved_missing_morning_delivery_v1 as saved
from saved_missing_morning_projection_v1 import RECEIPT_SCHEMA
import test_missing_morning_continuation_v1 as continuation_fixture
from test_missing_morning_parent_fixture import DAY, SOURCE, canonical, digest, put, signed

NATIVE = all(os.environ.get(k) for k in
    ("G11_AUTHORITY_TEST_MODULE", "G11_RESCUE_TEST_MODULE", "G11_OFFICIAL_TEST_MODULE"))
RUN = "47480000000"
BASE = "g11-state-v4-published-2026-12-05-47470000000-1-checkpoint"
KEYS = ("20261205-01-01", "20261205-01-02")


class CompactKeyTests(unittest.TestCase):
    def test_distinct_critical_warm_pre_post_bind_same_real_run(self):
        keys = []
        for capture in ("critical", "warm"):
            for stage in ("pre", "post"):
                key = compact.delta_key_for(DAY, RUN, stage, capture)
                self.assertEqual(compact.key_info(key), (DAY, RUN, stage))
                self.assertEqual(compact.capture_stage_from_key(key), capture)
                keys.append(key)
        self.assertEqual(len(set(keys)), 4)
        self.assertEqual(len({compact.paths(s, capture_stage=c)[0] for c in ("critical", "warm")
                              for s in ("pre", "post")}), 4)

    def test_normal_foreign_and_synthetic_run_keys_fail_closed(self):
        for key in (BASE, "g11-state-v4-rescue-delta-2026-12-06-1-post",
                    "g11-state-v4-rescue-delta-2026-12-05-01-post",
                    "g11-state-v4-rescue-delta-2026-12-05-1-other-post"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compact.key_info(key)

    def test_original_eight_request_budget_is_not_multiplied(self):
        sources = [kind + "-20261205-01-" + str(race).zfill(2)
                   for race in range(1, 6) for kind in ("beforeinfo", "odds3t")]
        self.assertEqual(len(compact._capture_budget({"ACQUIRED": sources[:8]})), 8)
        for value in ({"ACQUIRED": sources}, {"ACQUIRED": sources[:2], "LATE_CAPTURED": sources[:1]},
                      {"ACQUIRED": ["beforeinfo-20261206-01-01"]}):
            with self.assertRaises(ValueError):
                compact._capture_budget(value)


@unittest.skipUnless(NATIVE, "exact external authority, rescue and store are required")
class NativeCompactTests(unittest.TestCase):
    def setUp(self):
        # This existing fixture performs the unmocked retained parent verification,
        # source restore and real store initialization before its collector doubles.
        self.fixture = continuation_fixture.RetainedMissingMorningContinuationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root, self.state, self.source = self.fixture.root, self.fixture.state, self.fixture.source
        self.out = self.root / "compact-output"
        self.out.mkdir()
        self.cipher = self.root / "cache/state.tgz.gpg"
        self.cipher.parent.mkdir()
        self.gnupg = self.root / "gnupg"
        self.gnupg.mkdir(mode=0o700)
        # No test needs an agent-backed passphrase cache. Authentication and the
        # production cipher/command remain real on local and hosted runners.
        (self.gnupg / "gpg.conf").write_text("no-symkey-cache\ns2k-count 65536\n", encoding="utf-8")
        self.fixture.now = datetime.fromisoformat(DAY + "T08:58:00.123457+09:00")
        self.key = compact.checkpoint_key(DAY, RUN)
        self.args = dict(state=self.state, cipher=self.cipher, out=self.out)
        env = {"GITHUB_REPOSITORY": compact.REPOSITORY, "GITHUB_REF": "refs/heads/main",
               "GITHUB_RUN_ID": RUN, "GITHUB_RUN_ATTEMPT": "1", "GNUPGHOME": str(self.gnupg),
               "G11_PRIVATE_REPO_TOKEN": "synthetic-checkpoint-test-secret",
               "G11_MISSING_MORNING_RESCUE": "false", "GITHUB_OUTPUT": str(self.out / "outputs")}
        for context in (patch.dict(os.environ, env), patch.object(subprocess, "run", self.fixture.real_subprocess_run),
                        patch.object(compact, "SOURCE_ROOT", self.source),
                        patch.object(compact, "BOUNDARY", self.fixture.cert["authority_sha256"])):
            context.start(); self.addCleanup(context.stop)
        self._baseline()
        self.accepted = deepcopy(self.feed)
        self.received = datetime.fromisoformat(DAY + "T08:55:00+09:00")
        context = patch.object(hot, "fetch_stored_rescue", side_effect=self._site)
        context.start(); self.addCleanup(context.stop)
        original_remote = ordinary.require_remote_base
        context = patch.object(ordinary, "require_remote_base", side_effect=lambda key:
            original_remote(key, query=lambda _url: {"actions_caches": [
                {"key": key, "ref": "refs/heads/main"}]}))
        context.start(); self.addCleanup(context.stop)
        self._full_base()

    def _baseline(self):
        original = deepcopy(self.fixture.feed)
        original["source"]["run_id"] = saved.FAILED_RUN
        original["races"] = []
        for key in KEYS:
            row = deepcopy(self.fixture.feed["races"][0])
            row.update(key=key, race=int(key[-2:]), deadline_jst=DAY + "T09:20:00+09:00")
            for name, field in (("current-growth-p3-", "p3_snapshot_sha256"),
                                ("abeken-v53-shadow-morning-", "v4_snapshot_sha256")):
                target = put(self.state, "rescue/store/snapshots/morning/" + name + key + ".json",
                    {"synthetic_transport_fixture": True, "race_key": key, "kind": name})
                at = datetime.fromisoformat(DAY + "T08:51:00+09:00").timestamp()
                os.utime(target, (at, at))
                row["same_day_rescue_lock"][field] = digest(target.read_bytes())
            row["p3_snapshot_sha256"] = row["same_day_rescue_lock"]["p3_snapshot_sha256"]
            row["abeken_shadow"]["v53"]["morning"]["snapshot_sha256"] = row["same_day_rescue_lock"]["v4_snapshot_sha256"]
            original["races"].append(row)
        original["same_day_rescue"]["rescued_race_count"] = 2
        original["counts"].update(races=2, excluded=2, pending=2)
        self.feed = original
        put(self.state, "rescue/feed.json", original)
        evidence = {"schema": "G11_SAVED_RESCUE_AUTHENTICATED_FULL_CHECKPOINT_V1",
            "day": DAY, "source_sha": SOURCE, "boundary_sha256": self.fixture.cert["authority_sha256"],
            "encrypted_file_sha256": saved.AUDITED_CIPHER_SHA256}
        locks = {row["key"]: row["same_day_rescue_lock"] for row in original["races"]}
        receipt = {"schema": RECEIPT_SCHEMA, "operational_date_jst": DAY, "runtime_source_sha": SOURCE,
            "source_run_id": saved.FAILED_RUN, "boundary_sha256": self.fixture.cert["authority_sha256"],
            "checkpoint_evidence_sha256": digest(canonical(evidence)), "snapshot_inventory_sha256": "a" * 64,
            "feed_sha256": digest(canonical(original) + b"\n"), "original_lock_evidence_sha256": digest(canonical(locks)),
            "projected_at_jst": DAY + "T08:54:00+09:00", "publication_safety_margin_seconds": 900,
            "rescued_races": 2, "excluded_past_deadline_races": 0, "unavailable_races": 0,
            "generation_evidence_created": False, "prediction_recalculation": 0, "acquisition_executed": False,
            "normal_locks_written": 0, "research_writes": 0, "state_unchanged": True,
            "canonical_morning_promoted": False, "site_write": False}
        receipt = signed(receipt, "receipt_sha256")
        binding = {"schema": saved.SAVED_SCHEMA, "checkpoint_evidence": evidence,
            "projection_receipt": receipt, "original_state_inventory_sha256": "b" * 64,
            "delivery_run_id": "47469000000", "wire_payload_sha256": digest(canonical(original))}
        put(self.state, "rescue/saved-projection.json", signed(binding, "binding_sha256"))
        # Retained bytes unrelated to LIVE must also survive full reconstruction.
        put(self.state, "historical/retained.bin", b"synthetic retained history\x00" * 1000)
        (self.state / "historical/empty").mkdir()

    def _site(self, *_args, **_kwargs):
        raw = canonical(self.accepted)
        return deepcopy(self.accepted), {"x-g11-source-feed-sha256": digest(raw),
            "x-g11-received-at": self.received.isoformat()}, raw

    def _full_base(self):
        with checkpoint.secret_pipe((os.environ["G11_PRIVATE_REPO_TOKEN"] + "\n").encode()) as fd:
            checkpoint.encrypt(self.state, self.cipher, passphrase_fd=fd)
        archive = self.root / "base.tgz"
        compact._decrypt(self.cipher, archive)
        shutil.rmtree(self.state)
        extract_complete_state(archive, self.state, inventory_path=self.out / "base-inventory.json")
        self.base_archive = archive
        self.base_cipher_sha = checkpoint.file_sha(self.cipher)
        compact.retain_base(DAY, BASE, **self.args)

    def _native_result(self, key, *, remaining=None, capture_stage="critical", budget=8):
        records_path = self.state / "rescue/live-write-receipts.json"
        records = compact.read(records_path) if records_path.exists() else {}
        candidate_path = self.state / "rescue/predeadline-checkpoint-feed.json"
        candidate = compact.read(candidate_path) if candidate_path.exists() else deepcopy(self.feed)
        row = next(row for row in candidate["races"] if row["key"] == key)
        for prefix, engine in (("current-growth-p3-live-", "p3"), ("abeken-v53-shadow-live-", "v4")):
            name = prefix + key
            path = put(self.state, compact.LIVE_PREFIX + name + ".json", {"STAGE": "PREDEADLINE",
                "NAME": name, "PAYLOAD": {"RACE_KEY": key, "FORMAL_USE": False,
                    "PURCHASE_EXECUTED": False, "synthetic_transport_fixture": True}, "SOURCE_RECEIPTS": []})
            stamp = self.fixture.now.timestamp()
            os.utime(path, (stamp, stamp))
            saved_at = datetime.fromtimestamp(path.stat().st_mtime, missing.JST).isoformat()
            records[name] = {"snapshot_sha256": digest(path.read_bytes()), "saved_at_jst": saved_at}
            view = {"snapshot_sha256": records[name]["snapshot_sha256"], "status": "READY",
                    "captured_at_jst": saved_at, "locked_at_jst": saved_at, "practical_bets": ["1-2-3"]}
            if engine == "p3":
                row["predeadline"] = view
                row["pre_race_v2"] = {"final": {"snapshot_sha256": view["snapshot_sha256"],
                    "captured_at_jst": saved_at, "locked_at_jst": saved_at}}
            else:
                row["abeken_shadow"]["v53"]["live"] = view
        put(self.state, "rescue/live-write-receipts.json", records)
        candidate["source"]["run_id"] = int(os.environ["GITHUB_RUN_ID"])
        candidate["generated_at_jst"] = self.fixture.now.isoformat()
        put(self.out, "feed.json", candidate)
        acquisition = {"ACQUIRED": ["beforeinfo-" + key, "odds3t-" + key], "LATE_CAPTURED": []}
        if remaining is not None:
            acquisition["WARM_REMAINING"] = remaining
        result = {"STATUS": "SAME_DAY_RESCUE_COMPLETE", "PHASE": "PREDEADLINE_RESCUE",
            "OPERATIONAL_DATE_JST": DAY, "FEED_EMITTED": True, "MORNING_IMMUTABLE": True,
            "NORMAL_SNAPSHOTS_IMMUTABLE": True, "MODELS_IMMUTABLE": True,
            "CANONICAL_MORNING_PROMOTED": False, "ACQUISITION": acquisition,
            "CAPTURE_STAGE": capture_stage, "CAPTURE_BUDGET": budget}
        put(self.out, "result.json", result)
        put(self.state, "rescue/predeadline-audit.json", result)
        self.last_candidate = candidate
        return candidate

    def _roundtrip(self, stage, capture="critical"):
        prepared = compact.capture(DAY, self.key, stage, capture_stage=capture, **self.args)
        self.assertTrue(prepared["prepared"])
        self.assertNotIn("ready", prepared)
        path = compact.paths(stage, self.out, capture)[0]
        remote = self.root / (capture + "-" + stage + "-remote.gpg")
        shutil.copyfile(path, remote)
        path.unlink()
        shutil.copyfile(remote, path)
        value = compact.verify(DAY, self.key, stage, "true", capture_stage=capture, **self.args)
        self.assertTrue(value["ready"])
        return value

    def _publish(self, key):
        self.accepted = deepcopy(self.last_candidate)
        self.received = self.fixture.now.replace(second=self.fixture.now.second + 1)
        self.fixture.now = self.fixture.now.replace(second=self.fixture.now.second + 3)
        receipt = {"schema": "G11_DELAYED_RESCUE_PREDEADLINE_DELIVERY_V1", "status": "PASS",
            "operational_date_jst": DAY, "authority_sha256": self.fixture.cert["authority_sha256"],
            "site_get_readback": "PASS", "new_live_locks": [key], "new_v4_live_locks": [key],
            "site_payload_sha256": digest(canonical(self.accepted)), "not_published_after_deadline": [],
            "publication_timing": {"verified_at": self.fixture.now.isoformat()}}
        put(self.state, "rescue/predeadline-delivery.json", receipt)

    def _restore(self, value):
        expected = compact._inventory(self.state)
        index_bytes = (self.out / "base-inventory.json").read_bytes()
        with patch.dict(os.environ, {"GITHUB_RUN_ID": str(int(RUN) + 1)}):
            compact.inspect_recovery(DAY, value["delta_key"], "true", BASE, out=self.out)
            shutil.rmtree(self.state)
            extract_complete_state(self.base_archive, self.state, inventory_path=self.out / "base-inventory.json")
            compact.retain_base(DAY, BASE, **self.args)
            compact.restore(DAY, BASE, value["delta_key"], **self.args)
        actual = compact._inventory(self.state)
        self.assertTrue(compact._same_snapshot_index(actual, expected))
        self.assertEqual((self.out / "base-inventory.json").read_bytes(), index_bytes)
        self.assertEqual(checkpoint.file_sha(self.cipher), self.base_cipher_sha)
        self.assertFalse((self.state / "daily-runtime" / DAY / "authority.json").exists())
        self.assertEqual(missing.verify_boundary(self.state / "rescue", DAY,
                         allow_night_rollover=True), self.fixture.cert)

    def test_complete_pre_post_remote_roundtrip_preserves_every_byte_mode_and_mtime(self):
        self._native_result(KEYS[0], remaining=6)
        self._roundtrip("pre")
        self._publish(KEYS[0])
        value = self._roundtrip("post")
        self.assertTrue((self.state / "rescue/live-delivery-history" / (RUN + ".json")).is_file())
        self._restore(value)

    def test_same_run_warm_uses_only_unspent_slots_and_keeps_first_post(self):
        self._native_result(KEYS[0], remaining=6)
        self._roundtrip("pre")
        self._publish(KEYS[0]); self._roundtrip("post")
        first = (self.state / "rescue/live-delivery-history" / (RUN + ".json")).read_bytes()
        self.fixture.now = datetime.fromisoformat(DAY + "T09:00:00+09:00")
        self._native_result(KEYS[1], capture_stage="warm", budget=6)
        self._roundtrip("pre", "warm")
        self._publish(KEYS[1]); value = self._roundtrip("post", "warm")
        self.assertEqual((self.state / "rescue/live-delivery-history" / (RUN + ".json")).read_bytes(), first)
        self.assertTrue((self.state / "rescue/live-delivery-history" / (RUN + "-warm.json")).is_file())
        self._restore(value)

    def test_remote_miss_and_ciphertext_tamper_never_mark_ready(self):
        self._native_result(KEYS[0])
        compact.capture(DAY, self.key, "pre", **self.args)
        with self.assertRaisesRegex(ValueError, "EXACT_REMOTE_READBACK"):
            compact.verify(DAY, self.key, "pre", "false", **self.args)
        cipher, _, proof = compact.paths("pre", self.out)
        raw = bytearray(cipher.read_bytes()); raw[len(raw) // 2] ^= 1; cipher.write_bytes(raw)
        with self.assertRaises(ValueError):
            compact.verify(DAY, self.key, "pre", "true", **self.args)
        self.assertFalse(proof.exists())

    def test_mutated_model_original_morning_and_history_are_rejected(self):
        self._native_result(KEYS[0])
        names = ["historical/retained.bin", "rescue/store/snapshots/morning/current-growth-p3-" + KEYS[0] + ".json",
                 "rescue/store/" + next(iter(self.fixture.cert["model_files"]))]
        for name in names:
            path = self.state / name
            raw, info = path.read_bytes(), path.stat()
            path.write_bytes(raw + b"tamper")
            with self.assertRaises((ValueError, RuntimeError)):
                compact.capture(DAY, self.key, "pre", **self.args)
            path.write_bytes(raw); os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))

    def test_existing_unpublished_live_receipt_cannot_be_removed(self):
        self._native_result(KEYS[0])
        # Retain this saved, still-unpublished LOCK in a new actual full base.
        self._full_base()
        path = self.state / "rescue/live-write-receipts.json"
        original = compact.read(path)
        first_name = next(iter(original))
        first_path = self.state / compact.LIVE_PREFIX / (first_name + ".json")
        self.assertEqual(first_path.stat().st_mtime_ns % 1_000_000_000, 0)
        self.assertNotEqual(datetime.fromisoformat(original[first_name]["saved_at_jst"]).microsecond, 0)
        # Publish another race. The fractional original LOCK remains unpublished
        # through capture, exact remote readback and complete reconstruction.
        self._native_result(KEYS[1])
        self._roundtrip("pre")
        self._publish(KEYS[1])
        self._restore(self._roundtrip("post"))
        self.assertIsNone(self.accepted["races"][0].get("predeadline"))
        retained = compact.read(path)
        self.assertEqual(retained[first_name], original[first_name])
        for changed, error in (
                ({name: value for name, value in retained.items() if name != first_name},
                 "PRIOR_LIVE_RECEIPT_CHANGED"),
                ({**retained, first_name: {"snapshot_sha256": "0" * 64,
                  "saved_at_jst": retained[first_name]["saved_at_jst"]}},
                 "ACTUAL_LIVE_SAVE_BINDING")):
            put(self.state, "rescue/live-write-receipts.json", changed)
            with self.assertRaisesRegex(ValueError, error):
                compact.capture(DAY, self.key, "pre", **self.args)

    def test_new_live_cannot_claim_full_tar_second_precision(self):
        self._native_result(KEYS[0])
        path = self.state / compact.LIVE_PREFIX / ("current-growth-p3-live-" + KEYS[0] + ".json")
        seconds = path.stat().st_mtime_ns // 1_000_000_000 * 1_000_000_000
        os.utime(path, ns=(seconds, seconds))
        with self.assertRaisesRegex(ValueError, "ACTUAL_LIVE_SAVE_BINDING"):
            compact.capture(DAY, self.key, "pre", **self.args)

    def test_tampered_authenticated_cipher_is_rejected_before_reconstruction(self):
        self._native_result(KEYS[0])
        value = compact.capture(DAY, self.key, "pre", **self.args)
        before = compact._inventory(self.state)
        cipher = compact.paths("pre", self.out)[0]
        raw = bytearray(cipher.read_bytes()); raw[len(raw) // 2] ^= 1; cipher.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "DELTA_AUTHENTICATION"):
            compact.inspect_recovery(DAY, value["delta_key"], "true", BASE, out=self.out)
        self.assertFalse((self.out / "rescue-compact-recovery.json").exists())
        self.assertTrue(compact._same_snapshot_index(compact._inventory(self.state), before))

    def test_empty_directory_mode_and_unknown_files_are_in_complete_inventory(self):
        self._native_result(KEYS[0])
        path = self.state / "historical/empty"
        original = path.stat().st_mode & 0o777
        path.chmod(0o700 if original != 0o700 else 0o755)
        with self.assertRaisesRegex(ValueError, "DIRECTORY_MODE_CHANGED"):
            compact.capture(DAY, self.key, "pre", **self.args)
        path.chmod(original)
        put(self.state, "unadmitted/new.bin", b"not omitted from the complete target")
        with self.assertRaisesRegex(ValueError, "UNADMITTED_NEW_FILE"):
            compact.capture(DAY, self.key, "pre", **self.args)

    def test_normal_or_untyped_authority_never_becomes_a_rescue_base(self):
        path = self.state / "rescue/boundary.json"
        value = compact.read(path); value.pop("bootstrap_mode")
        put(self.state, "rescue/boundary.json", signed(value, "authority_sha256"))
        with self.assertRaises((ValueError, RuntimeError)):
            compact.retain_base(DAY, BASE, **self.args)
        self.assertFalse((self.state / "daily-runtime" / DAY / "authority.json").exists())

    def test_current_day_capture_and_bounded_night_restore_are_distinct(self):
        self._native_result(KEYS[0]); value = self._roundtrip("pre")
        self.fixture.now = datetime.fromisoformat("2026-12-06T01:00:00+09:00")
        with self.assertRaises((ValueError, RuntimeError)):
            compact.capture(DAY, self.key, "pre", **self.args)
        # The native boundary verifier is used, including the original rollover.
        self._restore(value)
        self.fixture.now = datetime.fromisoformat("2026-12-06T02:00:00+09:00")
        with self.assertRaises((ValueError, RuntimeError)):
            compact.inspect_recovery(DAY, value["delta_key"], "true", BASE, out=self.out)

    def test_warm_cannot_precede_verified_critical_post(self):
        self._native_result(KEYS[0], remaining=6)
        with self.assertRaises((ValueError, RuntimeError, FileNotFoundError)):
            compact.capture(DAY, self.key, "pre", capture_stage="warm", **self.args)


if __name__ == "__main__":
    unittest.main()
