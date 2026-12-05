"""Saved-only projection contracts plus the exact retained renderer/WILD guard.

The unit cases isolate authenticated inventory admission, which is exercised by
test_audit_saved_missing_morning_v1. The optional native cases import the full
pinned private runtime supplied by CI. Official readers are synthetic there;
the renderer and failing WILD status validator are their real retained code.
The separate read-only production audit checks the actual saved input graph.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import ast
import ctypes
import ctypes.util
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import unicodedata
from unittest.mock import patch
from urllib.parse import urlparse

import audit_saved_missing_morning_v1 as audit
import saved_missing_morning_projection_v1 as saved

DAY, SOURCE = saved.DAY, saved.SOURCE
NOW = datetime.fromisoformat(DAY + "T10:00:00+09:00")
KEYS = ["20261205-01-0" + str(i) for i in range(1, 5)]
SOURCE_ROOT = os.environ.get("G11_SAVED_PROJECTION_SOURCE_ROOT", "")
OFFICIAL_FILE = os.environ.get("G11_OFFICIAL_TEST_MODULE", "")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def signed(value):
    return {**value, "CONTENT_SHA256": hashlib.sha256(canonical(value)).hexdigest()}


def certificate():
    return {"bootstrap_mode": saved.missing.MODE, "operational_date_jst": DAY,
            "runtime_source_sha": SOURCE, "authority_sha256": "a" * 64,
            "created_at_jst": DAY + "T09:41:00+09:00", "model_set_sha256": "b" * 64,
            "abeken_v53": {"version": "TEST-V53", "logic_version": "TEST-LOGIC"},
            "source_files": {}, "model_files": {}, "preserved_canonical_lock_files": {}}


def fixture_feed():
    rows, proofs = [], {}
    for key, time in zip(KEYS, ("11:00", "10:05", "09:55", "12:00")):
        proof = {"deadline_jst": DAY + "T" + time + ":00+09:00",
                 "p3_snapshot_sha256": "c" * 64, "v4_snapshot_sha256": "d" * 64,
                 "p3_locked_at_jst": DAY + "T09:47:20+09:00",
                 "v4_locked_at_jst": DAY + "T09:47:10+09:00",
                 "official_input_sha256": "e" * 64, "p3_prediction_sha256": "f" * 64}
        if key != KEYS[-1]:
            proofs[key] = proof
        rows.append({"key": key, "date_jst": DAY, "venue": "TEST", "venue_code": "01",
            "race": int(key[-1]), "deadline_jst": proof["deadline_jst"], "result_trifecta": None,
            "payout": None, "predeadline": None, "result_meta": {}, "actual_purchase": {},
            "top_boat": 1, "axis": 1, "production_points": 1, "practical_bets": ["1-2-3"],
            "validation_bets": ["1-3-2"], "prediction": "saved prediction", "trifecta_confidence": {},
            "p3_logic_id": "CURRENT_GROWTH_P3", "p3_snapshot_sha256": proof["p3_snapshot_sha256"],
            "p3_production_bets": ["1-2-3"], "wild_pack": {"wild4": {"eligible": 4020}},
            "abeken_shadow": {"morning": {"practical_bets": ["1-2-3"]}, "v53": {
                "formal_use": False, "legacy_45_fallback": False,
                "runtime_version": "TEST-V53", "runtime_logic_version": "TEST-LOGIC",
                "morning": {"snapshot_sha256": proof["v4_snapshot_sha256"],
                            "locked_at_jst": proof["v4_locked_at_jst"]}}}})
    feed = {"schema": "G11_PUBLIC_APP_FEED_V2", "status": "PASS", "stage": "MORNING",
            "operational_date_jst": DAY, "source": {"github_sha": SOURCE, "projection_sha256": "1" * 64},
            "races": rows, "abeken": {"predictions_emitted": 4}, "capabilities": {
                "wild_pack": "bad", "true_ai_status": "bad", "canonical_authorities": "bad"},
            "wild_pack": {"eligible": 4020}, "canonical_authorities": {"wild_pack": {}}, "integrity": {}}
    return feed, proofs


def unit_normalize(feed):
    feed.update(CANONICAL_MORNING_PROMOTED=False, RESEARCH_ELIGIBLE_AS_MORNING=False,
                MORNING_HISTORY_BACKFILL=False, ACCOUNTING_CLASS="TODAY_RESCUE")
    feed["counts"] = {"races": len(feed["races"]), "formal": 0, "research_samples": 0}
    for row in feed["races"]:
        row.update(formal_status="EXCLUDED", research_eligible=False, research_finance={"status": "NOT_ELIGIBLE"})
        row.pop("abeken_shadow", None)


class SavedProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.state = self.root / "state"; self.source = self.root / "source"
        (self.state / "rescue/store/g11").mkdir(parents=True); self.source.mkdir()
        (self.state / "immutable-test-input").write_text("synthetic test only")
        self.feed, rows = fixture_feed(); self.cert = certificate(); self.calls = []
        self.verified = {"certificate": self.cert, "rows": rows, "official_input_sha256": "e" * 64,
                         "workbook_sha256": "1" * 64, "snapshot_inventory_sha256": "2" * 64}
        self.evidence = {"schema": audit.EVIDENCE_SCHEMA, "synthetic_test_only": True}
        self.publication = {"STATUS": "PASS", "READ_ONLY": True, "LIVE_BY_RACE": {}}
        def forbidden(*args, **kwargs):
            raise RuntimeError("ORDINARY_FORMAL_DISPLAY_GUARD")
        self.feedlib = types.SimpleNamespace(_wild_pack_public_projection=forbidden,
                                            _true_ai_public_status=forbidden,
                                            _abeken_public_projection=forbidden)
        namespace = {"feedlib": self.feedlib, "_canonical_authorities": forbidden,
                     "deepcopy": deepcopy, "_payload": self.feed, "DAY": DAY}
        exec("def build_feed(store, *, run_id, github_sha, current_p3_publication, relay_phase):\n"
             "    true = feedlib._true_ai_public_status(store / 'g11/true-ai-status.json')\n"
             "    feedlib._wild_pack_public_projection(store, DAY, true)\n"
             "    _canonical_authorities(store, None)\n"
             "    return deepcopy(_payload)\n", namespace)
        self.relay = types.SimpleNamespace(build_feed=namespace["build_feed"], feedlib=self.feedlib,
            _morning_projection=lambda _: {"OPERATIONAL_DATE_JST": DAY},
            current_growth_p3=types.SimpleNamespace(load_locked_publication=self.read_publication))
        for p in (patch.object(audit, "verified_saved", side_effect=lambda *a, **k: deepcopy(self.verified)),
                  patch.object(saved, "_load_runtime", return_value=(self.relay, types.SimpleNamespace(
                      normalize_nonresearch_feed=unit_normalize))),
                  patch.object(saved.missing, "verify_boundary", return_value=self.cert)):
            p.start(); self.addCleanup(p.stop)

    def read_publication(self, *args):
        self.calls.append("read-existing-locks")
        return deepcopy(self.publication)

    def project(self, **kwargs):
        return saved.project_saved(self.state, self.source, self.evidence, now=kwargs.pop("now", NOW), **kwargs)

    def test_only_saved_future_pair_is_visible_original_times_and_bytes_preserved(self):
        before = saved.missing.inventory(self.state)
        original_callbacks = vars(self.feedlib).copy()
        projected = self.project(); feed, receipt = projected["feed"], projected["receipt"]
        self.assertEqual(self.calls, ["read-existing-locks"])
        self.assertEqual(feed["same_day_rescue"]["rescued_race_count"], 1)
        self.assertEqual(feed["same_day_rescue"]["excluded_past_deadline_race_count"], 1)
        self.assertEqual(feed["same_day_rescue"]["unavailable_race_count"], 2)
        row = feed["races"][0]
        self.assertEqual(row["practical_bets"], ["1-2-3"])
        self.assertEqual(row["same_day_rescue_lock"]["p3_locked_at_jst"], DAY + "T09:47:20+09:00")
        self.assertEqual(row["same_day_rescue_lock"]["v4_locked_at_jst"], DAY + "T09:47:10+09:00")
        for hidden in feed["races"][1:]:
            self.assertEqual(hidden["practical_bets"], [])
            self.assertIsNone(hidden["prediction"])
            self.assertNotIn("p3_production_bets", hidden)
            self.assertNotIn("trifecta_confidence", hidden)
            self.assertNotIn("abeken_shadow", hidden)
        self.assertEqual(feed["abeken"]["predictions_emitted"], 1)
        self.assertNotIn("4020", json.dumps(feed))
        self.assertNotIn("wild_pack", feed); self.assertNotIn("daily_runtime", feed)
        self.assertFalse(receipt["generation_evidence_created"])
        self.assertEqual(receipt["prediction_recalculation"], 0)
        self.assertEqual(receipt["feed_sha256"], saved.missing.sha(canonical(feed) + b"\n"))
        saved.missing.signed(receipt, "receipt_sha256")
        self.assertEqual(saved.missing.inventory(self.state), before)
        self.assertEqual(vars(self.feedlib), original_callbacks)
        for name in ("feed.json", "generation-evidence.json", "delivery.json"):
            self.assertFalse((self.state / "rescue" / name).exists())
        with self.assertRaisesRegex(RuntimeError, "ORDINARY_FORMAL_DISPLAY_GUARD"):
            self.relay.build_feed(self.state / "rescue/store", run_id=1, github_sha=SOURCE,
                                 current_p3_publication=self.publication, relay_phase="morning")

    def test_native_hash_or_v53_time_mismatch_is_not_hidden_as_unavailable(self):
        for field, value in (("p3_snapshot_sha256", "9" * 64), ("v4_locked_at_jst", DAY + "T09:48:00+09:00")):
            with self.subTest(field=field):
                old = self.verified["rows"][KEYS[0]][field]
                self.verified["rows"][KEYS[0]][field] = value
                with self.assertRaisesRegex(RuntimeError, "NATIVE_SAVED_PREDICTION_BINDING"):
                    self.project()
                self.verified["rows"][KEYS[0]][field] = old

    def test_preboundary_lock_later_phase_and_bad_workbook_fail(self):
        self.verified["rows"][KEYS[0]]["p3_locked_at_jst"] = DAY + "T09:00:00+09:00"
        with self.assertRaisesRegex(RuntimeError, "ORIGINAL_LOCK_TIMES"): self.project()
        self.verified["rows"][KEYS[0]]["p3_locked_at_jst"] = DAY + "T09:47:20+09:00"
        self.publication["LIVE_BY_RACE"] = {KEYS[0]: {}}
        with self.assertRaisesRegex(RuntimeError, "READ_ONLY_PUBLICATION"): self.project()
        self.publication["LIVE_BY_RACE"] = {}
        self.verified["workbook_sha256"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "WORKBOOK_SOURCE_BINDING"): self.project()

    def test_no_current_margin_and_wrong_day_or_mode_fail(self):
        with self.assertRaisesRegex(RuntimeError, "NO_SAVED_RACE_WITH_CURRENT_PUBLICATION_MARGIN"):
            self.project(now=datetime.fromisoformat(DAY + "T11:01:00+09:00"))
        with self.assertRaisesRegex(RuntimeError, "ACTUAL_DAY_AND_JST_TIME"):
            self.project(now=datetime.fromisoformat("2026-12-06T10:00:00+09:00"))
        self.cert["bootstrap_mode"] = "ordinary"
        with self.assertRaisesRegex(RuntimeError, "VERIFIED_TYPED_BOUNDARY_REQUIRED"): self.project()

    def test_reviewed_delivery_reserve_filters_before_checkpoint_without_changing_clock_or_locks(self):
        deadline = DAY + "T10:10:00+09:00"
        self.feed["races"][1]["deadline_jst"] = deadline
        self.verified["rows"][KEYS[1]]["deadline_jst"] = deadline
        self.cert["safety_margin_seconds"] = 300
        before = saved.missing.inventory(self.state)
        default = self.project()
        delivery = self.project(publication_margin_seconds=900)
        self.assertEqual(default["receipt"]["rescued_races"], 2)
        self.assertEqual(delivery["receipt"]["rescued_races"], 1)
        self.assertEqual(default["receipt"]["publication_safety_margin_seconds"], 300)
        self.assertEqual(delivery["receipt"]["publication_safety_margin_seconds"], 900)
        for result in (default, delivery):
            self.assertEqual(result["feed"]["generated_at_jst"], NOW.isoformat())
            self.assertEqual(result["feed"]["same_day_rescue"]["cutoff_at_jst"], NOW.isoformat())
            self.assertEqual(result["feed"]["same_day_rescue"]["safety_margin_seconds"], 300)
            self.assertEqual(result["receipt"]["projected_at_jst"], NOW.isoformat())
        self.assertEqual(default["feed"]["races"][0]["same_day_rescue_lock"],
                         delivery["feed"]["races"][0]["same_day_rescue_lock"])
        self.assertEqual(default["feed"]["races"][0]["practical_bets"],
                         delivery["feed"]["races"][0]["practical_bets"])
        self.assertEqual(delivery["feed"]["races"][1]["practical_bets"], [])
        self.assertEqual(saved.missing.inventory(self.state), before)

    def test_unreviewed_publication_reserve_fails_before_private_readers(self):
        for margin in (0, 60, 299, 301, 899, 901, True, "900", 900.0):
            with self.subTest(margin=margin), self.assertRaisesRegex(RuntimeError, "REVIEWED_PUBLICATION_MARGIN"):
                self.project(publication_margin_seconds=margin)
        self.assertEqual(self.calls, [])

    def test_authentication_rejection_precedes_any_private_reader(self):
        with patch.object(audit, "verified_saved", side_effect=RuntimeError("EXACT_CACHE_IDENTITY_MISMATCH")):
            with self.assertRaisesRegex(RuntimeError, "EXACT_CACHE_IDENTITY_MISMATCH"): self.project()
        self.assertEqual(self.calls, [])

    def test_existing_feed_or_generation_evidence_cannot_be_rebuilt(self):
        for name in ("feed.json", "generation-evidence.json", "delivery.json"):
            path = self.state / "rescue" / name; path.write_text("immutable")
            with self.assertRaisesRegex(RuntimeError, "ALREADY_PUBLISHED_OR_GENERATED"): self.project()
            path.unlink()

    def test_real_clock_is_refreshed_after_native_rendering(self):
        later = datetime.fromisoformat(DAY + "T11:01:00+09:00")
        with patch.object(saved.missing, "clock", side_effect=[NOW, later]):
            with self.assertRaisesRegex(RuntimeError, "NO_SAVED_RACE_WITH_CURRENT_PUBLICATION_MARGIN"):
                saved.project_saved(self.state, self.source, self.evidence)

    def test_reader_write_network_and_process_attempts_are_blocked(self):
        attempts = ((lambda *_: (self.state / "forbidden").write_text("changed"), "WRITE_PROHIBITED"),
                    (lambda *_: socket.socket(), "NETWORK_OR_PROCESS_PROHIBITED"),
                    (lambda *_: subprocess.run(["true"]), "NETWORK_OR_PROCESS_PROHIBITED"))
        for call, reason in attempts:
            with self.subTest(reason=reason), patch.object(self.relay.current_growth_p3, "load_locked_publication", call):
                with self.assertRaisesRegex(RuntimeError, reason): self.project()
        self.assertFalse((self.state / "forbidden").exists())
        self.assertEqual(saved._GUARD_ACTIVE, 0)


def lha_fixture(data, name=b"B261205.TXT"):
    """Synthetic uncompressed level-zero LHA; no external archive command."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    body = b"-lh0-" + struct.pack("<III", len(data), len(data), 0)
    body += bytes((0x20, 0, len(name))) + name + struct.pack("<H", crc)
    return bytes((len(body), sum(body) & 0xff)) + body + data + b"\0"


def native_b_text(*, adjacent=False, held=()):
    text = "STARTB\n19BBGN\nSG 検証専用競走\n第 1日 2026年 12月5日\n"
    for race in range(1, 13):
        text += f" {race}R 一般 H1800m 電話投票締切予定11:{race:02d}\n"
        for boat in range(1, 6 if race in held else 7):
            rate = "21100.00" if adjacent and race == boat == 1 else "21 30.00"
            text += f"{boat} {6000 + race * 10 + boat:04d}試験選手35東京52A1 6.00 40.00 5.00 30.00 11 40.00 {rate}\n"
    return text


def native_b_store(official, root, text, quarantine):
    archive = lha_fixture(text.encode("cp932"))
    url = official.schedule_url(NOW.date())
    receipt = {"SOURCE_ID": "schedule-b-20261205", "SCHEMA": official.RECEIPT_SCHEMA,
        "URL": url, "FINAL_URL": url, "HOST": "www1.mbrace.or.jp",
        "STATUS": "HTTP_200_BYTE_EXACT_READBACK", "SHA256": hashlib.sha256(archive).hexdigest()}
    payload = {"OPERATIONAL_DATE_JST": DAY, "QUARANTINED_RACES": deepcopy(quarantine)}
    verified = {"SNAPSHOT": {"SOURCE_RECEIPTS": [receipt], "PAYLOAD": payload}}
    def response_bytes(source_id):
        if source_id != receipt["SOURCE_ID"] or hashlib.sha256(archive).hexdigest() != receipt["SHA256"]:
            raise AssertionError("SYNTHETIC_STORE_BYTE_BINDING")
        return archive
    return types.SimpleNamespace(root=root, response_bytes=response_bytes,
        load_verified_snapshot=lambda *a: deepcopy(verified)), payload, receipt


def native_abeken_fixture(official, legacy45, v53, store, keys):
    """Synthetic saved documents read by the actual native store and validators.

    No producer or model is called. The real store commits and later verifies
    the response-bound envelopes; saved decisions contain explicit test buys.
    """
    from morning_race_isolation_v1 import adapted_schedule, dependency_scope
    text = native_b_text(adjacent=True, held=(2,))
    quarantine = []
    races = adapted_schedule(official)(text, NOW.date(), quarantined_races=quarantine)
    races, quarantine = dependency_scope(races, quarantine, [])
    if set(keys) != {race.race_key for race in races}:
        raise AssertionError("NATIVE_SAVED_B_FIXTURE_KEYS")
    archive = lha_fixture(text.encode("cp932"))
    _, payload, receipt = native_b_store(official, store, text, quarantine)
    receipt["SIZE_BYTES"] = len(archive)
    receipt["CAPTURED_AT_JST"] = DAY + "T09:42:00+09:00"
    receipt["CONTENT_TYPE"] = "application/x-lzh-compressed"
    response = store / "responses" / receipt["SOURCE_ID"]
    response.mkdir(parents=True)
    (response / "response.bin").write_bytes(archive)
    (response / "receipt.json").write_bytes(canonical(receipt))
    (store / "snapshots").mkdir(exist_ok=True)
    artifact = official.OfficialArtifactStore(store)
    payload.update(RAW38_FIELDS=["標準レースキー"], RAW38_ROWS=[[key] for key in keys])
    official_input = artifact.commit_snapshot("morning", "official-day-input", payload, [receipt])
    cert = certificate()
    cert.update(schema="G11_DELAYED_MORNING_RECOVERY_BOUNDARY_V1", immutable=True,
        canonical_morning_promoted=False, research_eligible=False, same_day_results_used=False)
    cert["abeken_v53"] = {"logic_version": v53.RUNTIME_LOGIC_VERSION,
                          "version": v53.RUNTIME_DISPLAY_VERSION, "source_sha": SOURCE}
    cert.pop("authority_sha256")
    cert["authority_sha256"] = saved.missing.sha(canonical(cert))
    (store.parent / "boundary.json").write_bytes(canonical(cert) + b"\n")
    v53_payloads, legacy_payloads = {}, {}
    for key in keys:
        decision = {"MAIN_HEAD": 1, "SUB_HEAD_LIST": [], "HEAD_POOL": [1],
            "HEAD_RIGHT": {"1": "NORMAL"}, "SECOND_RIGHT": {"1": {"2": "NORMAL"}},
            "THIRD_RIGHT": {"1-2": {"3": "NORMAL"}}, "SPECIAL_POSITION_ROUTE": [],
            "BUY_SET": ["1-2-3"], "BUY_COUNT": 1, "RUNTIME_LOGIC_VERSION": v53.RUNTIME_LOGIC_VERSION,
            "MARK": {str(boat): "TEST" for boat in range(1, 7)}, "WIN_RIGHT": {"1": True},
            "FOLLOW_RIGHT": {"2": True}, "ELIGIBLE_HIMO_POOL": [2, 3]}
        v53.validate_decision(decision)
        v53_payload = {"RACE_KEY": key, "FORMAL_USE": False, "RESULT_FEEDBACK_TO_MODEL": False,
            "P3_INPUT_USED": False, "WILD_INPUT_USED": False,
            "INPUT_SNAPSHOT_SHA256": official_input["SHA256"], "RESULT": {
                "STATUS": "READY", "SNAPSHOT_TYPE": "MORNING", "RUNTIME_LOGIC_VERSION": v53.RUNTIME_LOGIC_VERSION,
                "RACE_ID": key, "RACE_DATE": DAY, "LEGACY_45_FALLBACK": False,
                "LOCKED_AT": DAY + "T09:47:20+09:00", "DECISION": decision}}
        artifact.commit_snapshot("morning", "abeken-v53-shadow-morning-" + key, v53_payload, [receipt])
        v53_payloads[key] = v53_payload
        legacy_result = {"SCHEMA": "G11_ABEKEN_PREDICTION_SNAPSHOT_V1", "MODEL_VERSION": legacy45.MODEL_VERSION,
            "BUY_LOGIC_SHA256": legacy45.BUY_LOGIC_SHA256, "RESULT_FEEDBACK_TO_MODEL": False,
            "P3_INPUT_USED": False, "TRUE_AI_INPUT_USED": False, "MARKET_ODDS_INPUT_USED": False,
            "FEATURE_ASOF_TIME_JST": DAY + "T09:42:00+09:00", "PREDICTION_LOCK_TIME_JST": DAY + "T09:47:19+09:00",
            "PREDICTION_STAGE": "MORNING", "MAIN_HEAD": 1, "SUB_HEAD_LIST": [], "HEAD_POOL": [1],
            "RANKED_BOATS": list(range(1, 7)), "BOATS": [{"BOAT": boat, "RANK": boat, "MARK": "TEST"}
                for boat in range(1, 7)], "HEAD_FORMATIONS": [{"HEAD": 1, "HEAD_ROLE": "MAIN"}],
            "PRACTICAL_BETS": ["1-2-3"], "MAIN_HEAD_BUY_COUNT": 1, "SUB_HEAD_BUY_COUNT": 0,
            "TOTAL_BUY_COUNT": 1, "MORNING_TO_LIVE_ADDED_BETS": [], "MORNING_TO_LIVE_REMOVED_BETS": [],
            "MORNING_TO_LIVE_REASONS": [], "TEXT_HEAD_FIXED": True, "ACTUAL_BUY_HEAD_SET": [1],
            "CONFIDENCE": "TEST_ONLY"}
        legacy45.public_snapshot(legacy_result)
        legacy_payload = {"STATUS": "ABEKEN_SHADOW_MORNING_COMPLETE_SCORE_ONLY", "RACE_KEY": key,
            "SCORE_ONLY": True, "RESULT_FEEDBACK_TO_MODEL": False, "RESULT": legacy_result}
        artifact.commit_snapshot("morning", "abeken-shadow-morning-" + key, legacy_payload, [receipt])
        legacy_payloads[key] = legacy_payload
    return {"store": artifact, "certificate": cert, "v53_payloads": v53_payloads,
            "legacy_payloads": legacy_payloads}


def retained_schedule_module():
    """Execute exact hash-verified native parser/binding bodies, without imports."""
    from test_missing_morning_parent_fixture import OFFICIAL_SHA256
    raw = Path(OFFICIAL_FILE).read_bytes()
    if hashlib.sha256(raw).hexdigest() != OFFICIAL_SHA256:
        raise AssertionError("EXACT_OFFICIAL_SOURCE_REQUIRED")
    functions = {"_require", "_sha", "_canonical_json_bytes", "_format_jst", "_normalize",
        "_clean_text", "_is_sg_event_title", "schedule_url", "decode_cp932",
        "parse_schedule_text", "parse_result_text", "_night_sg_race_keys_from_saved_b"}
    classes = {"PipelineError", "LzhExtractor", "ScheduleEntry", "RaceSchedule"}
    constants = {"JST", "VENUES", "RECEIPT_SCHEMA", "MAX_RESPONSE_BYTES", "_B_ENTRY_RE",
                 "_B_RACE_RE", "_SG_CANONICAL_EVENT_TITLES"}
    nodes = []
    for node in ast.parse(raw).body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__": nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in functions: nodes.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in classes: nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in node.targets): nodes.append(node)
    module = types.ModuleType("retained_test_saved_b")
    module.__dict__.update(__file__=OFFICIAL_FILE, ctypes=ctypes, Path=Path, re=__import__("re"),
        dataclass=dataclass, date=date, datetime=datetime, timedelta=timedelta, timezone=timezone,
        unicodedata=unicodedata, urlparse=urlparse, hashlib=hashlib, json=json,
        # The public source-pinned copier evaluates these two annotations;
        # neither value is used by the native parser or saved-B verifier body.
        OfficialArtifactStore=object, Any=object)
    with patch.dict(sys.modules, {module.__name__: module}):
        exec(compile(ast.fix_missing_locations(ast.Module(nodes, [])), str(OFFICIAL_FILE), "exec"), module.__dict__)
    return module


@unittest.skipUnless(OFFICIAL_FILE, "CI supplies exact retained official module")
class RetainedSavedBReplayTests(unittest.TestCase):
    def setUp(self):
        self.official = retained_schedule_module()
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name) / "rescue/store"; self.store.mkdir(parents=True)
        self.text = native_b_text(adjacent=True, held=(2,))
        from morning_race_isolation_v1 import adapted_schedule, dependency_scope
        quarantine = []
        races = adapted_schedule(self.official)(self.text, NOW.date(), quarantined_races=quarantine)
        races, quarantine = dependency_scope(races, quarantine, [])
        self.keys = {race.race_key for race in races}
        self.assertEqual(len(self.keys), 11)
        self.assertEqual(quarantine, [{"RACE_KEY": "20261205-19-02", "REASON": "B_ENTRY_CARDINALITY:19:2:5"}])
        self.artifact, self.payload, self.receipt = native_b_store(self.official, self.store, self.text, quarantine)

    def test_actual_approved_decoder_replays_saved_b_and_preserves_native_guards(self):
        official = self.official
        original = (official.parse_schedule_text, official._B_ENTRY_RE, official._night_sg_race_keys_from_saved_b)
        before = saved.missing.inventory(self.store)
        with saved._read_only():
            with self.assertRaisesRegex(official.PipelineError, "NIGHT_SG_OFFICIAL_B_QUARANTINE_BINDING"):
                original[2](self.artifact, NOW.date(), self.keys, saved._memory_extractor(official))
            with patch.object(official, "parse_result_text", side_effect=AssertionError("NO_PRIOR_K_PARSE")) as prior_parser:
                sg_keys, evidence = saved._saved_b_reparse(official, self.artifact, NOW.date(), self.keys)
                prior_parser.assert_not_called()
            self.assertEqual(sg_keys, self.keys)
            self.assertIs(evidence["OFFICIAL_B_REPARSED"], True)
            self.assertEqual(evidence["OFFICIAL_B_MEMBER_SHA256"], hashlib.sha256(self.text.encode("cp932")).hexdigest())
            self.assertEqual(evidence["OFFICIAL_B_RESPONSE_SHA256"], self.receipt["SHA256"])
            self.assertEqual(original, (official.parse_schedule_text, official._B_ENTRY_RE,
                                       official._night_sg_race_keys_from_saved_b))
            with self.assertRaisesRegex(official.PipelineError, "NIGHT_SG_OFFICIAL_B_QUARANTINE_BINDING"):
                original[2](self.artifact, NOW.date(), self.keys, saved._memory_extractor(official))
        self.assertEqual(saved.missing.inventory(self.store), before)

    def test_forged_quarantine_and_race_set_remain_rejected(self):
        original = deepcopy(self.payload["QUARANTINED_RACES"])
        cases = ([], [{"RACE_KEY": "20261205-19-02", "REASON": "B_ENTRY_CARDINALITY:19:2:6"}],
                 original + [{"RACE_KEY": "20261205-19-01", "REASON": "B_ENTRY_CARDINALITY:19:1:5"}])
        for quarantine in cases:
            self.payload["QUARANTINED_RACES"] = quarantine
            with self.subTest(quarantine=quarantine), saved._read_only():
                with self.assertRaisesRegex(self.official.PipelineError, "NIGHT_SG_OFFICIAL_B_QUARANTINE_BINDING"):
                    saved._saved_b_reparse(self.official, self.artifact, NOW.date(), self.keys)
        self.payload["QUARANTINED_RACES"] = original
        with saved._read_only(), self.assertRaisesRegex(self.official.PipelineError, "NIGHT_SG_SCHEDULE_LOCK_BINDING"):
            saved._saved_b_reparse(self.official, self.artifact, NOW.date(),
                                  (self.keys - {"20261205-19-01"}) | {"20261205-19-02"})

    def test_unexpected_prior_result_isolation_and_changed_adapter_are_held(self):
        for result in ([], [{"RACE_KEY": "20261204-19-01"}], None):
            self.payload["RESULT_QUARANTINE"] = result
            with self.subTest(result=result), saved._read_only():
                with self.assertRaisesRegex(RuntimeError, "SAVED_B_PRIOR_RESULT_ISOLATION_UNEXPECTED"):
                    saved._saved_b_reparse(self.official, self.artifact, NOW.date(), self.keys)
        del self.payload["RESULT_QUARANTINE"]
        with patch.object(saved, "PRODUCER_INPUT_ADAPTER_SHA256", "0" * 64), saved._read_only():
            with self.assertRaisesRegex(RuntimeError, "PRODUCER_INPUT_ADAPTER_SHA256"):
                saved._saved_b_reparse(self.official, self.artifact, NOW.date(), self.keys)


@unittest.skipUnless(OFFICIAL_FILE, "CI supplies exact retained official module")
class RetainedMemoryExtractorTests(unittest.TestCase):
    def test_exact_native_in_memory_extractor_needs_no_discovery_process_or_tempfile(self):
        # Execute unchanged retained extractor methods from hash-verified bytes.
        from test_missing_morning_parent_fixture import OFFICIAL_SHA256
        raw = Path(OFFICIAL_FILE).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), OFFICIAL_SHA256)
        nodes = []
        for node in ast.parse(raw).body:
            if isinstance(node, ast.ImportFrom) and node.module == "__future__": nodes.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name == "_require": nodes.append(node)
            elif isinstance(node, ast.ClassDef) and node.name in {"PipelineError", "LzhExtractor"}: nodes.append(node)
            elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "MAX_RESPONSE_BYTES" for t in node.targets): nodes.append(node)
        module = types.ModuleType("retained_test_extractor")
        module.__dict__.update(ctypes=ctypes, Path=Path, re=__import__("re"))
        exec(compile(ast.fix_missing_locations(ast.Module(nodes, [])), str(OFFICIAL_FILE), "exec"), module.__dict__)
        data = b"Synthetic saved official schedule for in-memory extraction test."
        with patch.object(ctypes.util, "find_library", side_effect=AssertionError("NO_DISCOVERY")), saved._read_only():
            extractor = saved._memory_extractor(module)
            self.assertEqual(extractor.extract_one(lha_fixture(data), "B261205.TXT"), data)
            with self.assertRaisesRegex(Exception, "LZH_MEMBER_SET"):
                extractor.extract_one(lha_fixture(data), "B261204.TXT")
            with self.assertRaisesRegex(Exception, "LZH_EXPECTED_MEMBER"):
                extractor.extract_one(lha_fixture(data), "../B261205.TXT")


def native_guard_fixture(store):
    """Only manifests/status needed to reach the real failing OOS guard."""
    models = store / "g11/wild-pack-models"
    values = {models / "acceptance-readback.json": {
        "SCHEMA": "G11_WILD_PACK_ACCEPTANCE_READBACK_V1", "STATUS": "PASS",
        "WILD4_CANDIDATES": 4027, "WILD4_FORMAL_ELIGIBLE": 4020, "WILD4_REJECTED": 7,
        "WILD4_CURRENT": False, "COUNTER_RESET": False, "P3_MUTATED": False, "OLD_P3_USED": False, "ABEKEN_USED": False},
        models / "morning/current-pack.json": {"SCHEMA": "G11_WILD_MORNING_CURRENT_PACK_V1",
            "STATUS": "CURRENT", "MODELS": dict.fromkeys(("WILD_HEAD", "WILD_SECOND", "WILD_THIRD"), {})},
        models / "pre_race/manifest.json": {"SCHEMA": "G11_WILD_PRE_RACE_CURRENT_PACK_V1", "STATUS": "CURRENT",
            "ELIGIBLE_RACES": 10000, "MODELS": dict.fromkeys(("WILD_HEAD", "WILD_SECOND", "WILD_THIRD"), {}),
            "COUNTER_RESET": False, "P3_MUTATED": False, "MORNING_MODEL_REUSED_AS_PRE_RACE_MODEL": False},
        store / "g11/wild-pack-oos/morning/bet-status.json": signed({
            "SCHEMA": "G11_WILD_BET_OOS_COLLECTION_STATUS_V1", "FULLY_OOS_UPSTREAM": True,
            "PREDICTION_TIME_ODDS": True, "P3_MUTATED": False, "BET_ELIGIBLE_RACES": 0, "TARGET_RACES": 10000})}
    for path, value in values.items():
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(canonical(value))


@unittest.skipUnless(SOURCE_ROOT, "CI supplies complete pinned d82 runtime via G11_SAVED_PROJECTION_SOURCE_ROOT")
class RetainedNativeRendererTests(unittest.TestCase):
    def test_real_formal_guard_remains_enforced_and_private_renderer_excludes_it(self):
        # No producer/collector is imported by this test fixture or invoked.
        # Actual module imports and renderer/guard bodies come from pinned d82.
        root = Path(SOURCE_ROOT).resolve(strict=True)
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / "rescue/store"; store.mkdir(parents=True)
            native_guard_fixture(store)
            old = list(sys.path); sys.path.insert(0, str(root))
            try:
                with saved._read_only():
                    relay = importlib.import_module("g11.relay.v1")
                    official = importlib.import_module("g11.canonical.official_pipeline")
                    legacy45 = importlib.import_module("g11.abeken.v1.abeken_shadow_v1")
                    v53 = importlib.import_module("g11.abeken.v53.abeken_shadow_v53_runtime")
                    normalizer = importlib.import_module("g11.relay.nonresearch_feed_v1")
            finally:
                sys.path[:] = old
            self.assertEqual(Path(relay.__file__).resolve(), root / "g11/relay/v1.py")
            callbacks = (relay.feedlib._wild_pack_public_projection,
                         relay.feedlib._true_ai_public_status, relay._canonical_authorities,
                         relay.feedlib._abeken_public_projection)
            with self.assertRaisesRegex(Exception, "WILD_BET_RUNTIME_STATUS"):
                callbacks[0](store, DAY, None)
            fields = relay.feedlib.LOCK49_FIELDS
            text = native_b_text(adjacent=True, held=(2,))
            from morning_race_isolation_v1 import adapted_schedule, dependency_scope
            quarantine = []
            races = adapted_schedule(official)(text, NOW.date(), quarantined_races=quarantine)
            races, quarantine = dependency_scope(races, quarantine, [])
            keys = [race.race_key for race in races]
            self.assertEqual(len(keys), 11)
            matrix = []
            for key in keys:
                race = int(key[-2:])
                values = {"標準レースキー": key, "日付": DAY, "場": "TEST", "場コード": "19",
                          "R": race, "締切": f"11:{race:02d}", "正式/除外": "EXCLUDED"}
                matrix.append([values.get(name) for name in fields])
            morning = {"OPERATIONAL_DATE_JST": DAY, "LOCK49_FIELDS": list(fields),
                       "LOCK49_ROWS": matrix}
            documents = native_abeken_fixture(official, legacy45, v53, store, keys)
            artifact, cert = documents["store"], documents["certificate"]
            receipts = artifact.load_verified_snapshot("morning", "official-day-input")["SNAPSHOT"]["SOURCE_RECEIPTS"]
            artifact.commit_snapshot("morning", "workbook-projection", morning, receipts)
            publication = {"STATUS": "PASS", "READ_ONLY": True, "RACE_KEYS": keys,
                "BY_RACE": {key: {"top_boat": 1, "practical_bets": ["1-2-3"], "production_points": 1,
                    "prediction": "Synthetic saved test projection"} for key in keys},
                "VERIFICATION_BY_RACE": {key: {"RACE_ID": key, "SCHEMA": relay.current_growth_p3.verification.SCHEMA}
                    for key in keys}, "LIVE_BY_RACE": {}, "LIVE_READBACK": {},
                "READBACK": {"SNAPSHOT_SHA256": dict.fromkeys(keys, "e" * 64)}, "PUBLISHED_AT_JST": NOW.isoformat()}
            original_official = (official.parse_schedule_text, official._B_ENTRY_RE,
                                 official._night_sg_race_keys_from_saved_b)
            with saved._read_only(), self.assertRaisesRegex(Exception, "NIGHT_SG_OFFICIAL_B_QUARANTINE_BINDING"):
                official._night_sg_race_keys_from_saved_b(artifact, NOW.date(), set(keys),
                                                        saved._memory_extractor(official))
            def baseline_saved_b(artifact, target, expected):
                return saved._saved_b_reparse(official, artifact, target, expected)
            ordinary = saved._private_function(relay.build_feed, _night_sg_race_keys=baseline_saved_b)
            before = saved.missing.inventory(store.parent)
            with saved._read_only():
                with self.assertRaisesRegex(Exception, "DAILY_AUTHORITY_FILE_MISSING"):
                    ordinary(store, run_id=saved.FAILED_RUN, github_sha=SOURCE,
                             relay_phase="morning", current_p3_publication=publication)
                feed = saved._render_nonformal(relay, store, cert, publication)
                self.assertEqual(len(feed["races"]), 11)
                for row in feed["races"]:
                    self.assertEqual(row["p3_production_bets"], ["1-2-3"])
                    self.assertEqual(row["abeken_shadow"]["morning"]["practical_bets"], ["1-2-3"])
                    self.assertEqual(row["abeken_shadow"]["v53"]["morning"]["practical_bets"], ["1-2-3"])
                    self.assertEqual(row["abeken_shadow"]["v53"]["morning"]["locked_at_jst"], DAY + "T09:47:20+09:00")
                self.assertEqual(feed["p3_morning_target_reconciliation"]["COUNTS"]["BET"], 11)
                normalizer.normalize_nonresearch_feed(feed)
                self.assertEqual(feed["stage"], "MORNING")
                self.assertIsNone(feed["wild_pack"])
                self.assertNotIn("true_ai", feed)
                self.assertEqual(feed["counts"]["formal"], 0)
                with self.assertRaisesRegex(Exception, "DAILY_AUTHORITY_FILE_MISSING"):
                    ordinary(store, run_id=saved.FAILED_RUN, github_sha=SOURCE,
                             relay_phase="morning", current_p3_publication=publication)
                with self.assertRaisesRegex(Exception, "WILD_BET_RUNTIME_STATUS"):
                    callbacks[0](store, DAY, None)
            self.assertEqual(saved.missing.inventory(store.parent), before)
            self.assertEqual(callbacks, (relay.feedlib._wild_pack_public_projection,
                relay.feedlib._true_ai_public_status, relay._canonical_authorities, relay.feedlib._abeken_public_projection))
            self.assertEqual(original_official, (official.parse_schedule_text, official._B_ENTRY_RE,
                                                official._night_sg_race_keys_from_saved_b))
            self.assertFalse((store.parent / "daily-runtime" / DAY / "authority.json").exists())


if __name__ == "__main__":
    unittest.main()
