"""Exercise typed rescue retention and continuation, never real acquisition.

The optional integration tests use the exact external private authority and
rescue modules. Collectors, scorers and Site transport are explicit doubles;
parent verification, archive restoration, boundary checks, public LIVE/NIGHT
orchestration and checkpoint eligibility execute their production code.
"""
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from datetime import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import checkpoint_authority_eligibility_v1 as gate
import daily_predeadline_authority_recovery_v1 as live
import daily_runtime_delivery_v1 as delivery
import hot_delta_transport_v1 as hot
import missing_morning_rescue_v1 as missing
from test_missing_morning_parent_fixture import (
    AUTHORITY_PATH, BASE_KEY, DAY, OFFICIAL_PATH, PARENT_DAY, RESCUE_PATH, SOURCE,
    build_parent_state, canonical, digest, load_store_initializer, put, signed,
)

AUTHORITY_FILE = os.environ.get("G11_AUTHORITY_TEST_MODULE", "")
RESCUE_FILE = os.environ.get("G11_RESCUE_TEST_MODULE", "")
OFFICIAL_FILE = os.environ.get("G11_OFFICIAL_TEST_MODULE", "")
KEY = "20261205-01-01"
ORIGIN = missing.SITE


class MissingAuthorityRemainsRejectedTests(unittest.TestCase):
    def test_missing_and_untyped_boundaries_cannot_open_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            put(state, "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
            for boundary in (None, {"schema": missing.SCHEMA},
                             {"bootstrap_mode": "MISSING_MORNING_FROM_PREVIOUS_NIGHT_TYPO"}):
                if boundary is not None:
                    put(state, "rescue/boundary.json", boundary)
                with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_UNKNOWN"):
                    gate.eligible(state, DAY)
            self.assertFalse((state / "daily-runtime" / DAY).exists())

    def test_marker_without_verified_parent_cannot_open_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            put(state, "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
            put(state, "rescue/boundary.json", {"bootstrap_mode": missing.MODE})
            now = datetime.fromisoformat(DAY + "T09:00:00+09:00")
            with patch.object(missing, "clock", return_value=now):
                with self.assertRaises(RuntimeError):
                    gate.eligible(state, DAY)
            self.assertFalse((state / "daily-runtime" / DAY).exists())


@unittest.skipUnless(AUTHORITY_FILE and RESCUE_FILE and OFFICIAL_FILE,
                     "supply exact external authority, rescue and store modules for retained-source integration")
class RetainedMissingMorningContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.now = datetime.fromisoformat(DAY + "T08:50:00+09:00")
        for p in (patch.object(missing, "clock", side_effect=lambda: self.now),
                  patch.object(live, "clock", side_effect=lambda: self.now),
                  patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "true",
                      "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": SOURCE, "G11_SYNC_OIDC": "test-only"})):
            p.start(); self.addCleanup(p.stop)
        self.fixture = build_parent_state(self.state, Path(AUTHORITY_FILE),
            rescue_module_path=Path(RESCUE_FILE), official_module_path=Path(OFFICIAL_FILE))
        self.owner = self.fixture["owner"]
        missing.preserve_previous_night(self.state, DAY, BASE_KEY, SOURCE)
        # The restore integration tests exercise the actual decrypt/reset hook.
        # Here retain only the same carried models before testing later phases.
        for name in ("snapshots", "responses"):
            shutil.rmtree(self.state / "store" / name)
        put(self.state, "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
        self.source = self.root / "restored-runtime"
        missing.restore_source(self.state, DAY, self.source)
        self.requests = []
        self.capture_calls = 0
        self.score_calls = 0
        self.result_calls = 0
        self.accepted = None
        self.accepted_raw = None
        self._install_private_doubles()
        # This lifecycle fixture already doubles the collector and predictor.
        # Separate exact-source suites exercise their capture/feature adapters.
        for p in (patch.object(live, '_missing_morning_live_features', side_effect=lambda _cert: nullcontext()),
                  patch('missing_morning_live_capture_v1.capture_scope',
                        side_effect=lambda *_args, **_kwargs: nullcontext(
                            lambda runner, **kwargs: runner.run_due_predeadline(**kwargs))),
                  patch('rescue_night_result_parser_v1.official_input_compatibility', side_effect=nullcontext)):
            p.start(); self.addCleanup(p.stop)
        previous = deepcopy(self.fixture["feed"])
        previous["transport"] = {"canonical_feed_sha256": self.fixture["checkpoint"]["feed_sha256"]}
        with patch("predeadline_watchdog_v1._get", side_effect=[previous, HTTPError("fixture", 404, "absent", {}, None)]):
            self.cert = missing.freeze(self.state, DAY, SOURCE, self.source)
        self._saved_initial_feed()
        previous_cwd = Path.cwd()
        os.chdir(self.source)
        self.addCleanup(os.chdir, previous_cwd)
        self.output = self.root / "output/feed.json"
        self.output.parent.mkdir()
        self.output.write_bytes((self.state / "rescue/feed.json").read_bytes())
        self.original_freeze = self.recovery.freeze
        self.original_verify = self.recovery.verify_boundary
        self.real_subprocess_run = subprocess.run
        for p in (patch.object(hot, "fetch", side_effect=self.site_read),
                  patch.object(hot, "fetch_stored_rescue", side_effect=self.site_read),
                  patch.object(delivery.hot, "project_morning_base"),
                  patch.object(subprocess, "run", side_effect=self.site_send),
                  patch("selective_alert_input_v1.deliver_optional", return_value={})):
            p.start(); self.addCleanup(p.stop)

    def _install_private_doubles(self):
        modules = {}
        for name in ("g11", "g11.relay", "g11.canonical", "g11.growth_p3", "g11.growth_p3.v1_1"):
            m = types.ModuleType(name)
            m.__path__ = [str(self.source / name.replace(".", "/"))]
            modules[name] = m
        for name, relative in (("g11.relay.daily_runtime_authority_v1", AUTHORITY_PATH),
                               ("g11.relay.delayed_morning_recovery_v1", RESCUE_PATH)):
            spec = importlib.util.spec_from_file_location(name, self.source / relative)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            modules[name] = m
        self.daily = modules["g11.relay.daily_runtime_authority_v1"]
        self.recovery = modules["g11.relay.delayed_morning_recovery_v1"]
        initializer = load_store_initializer(self.source / OFFICIAL_PATH)
        test = self

        class Store:
            def __init__(self, root): self.root = Path(root)
            initialize = classmethod(initializer.OfficialArtifactStore.initialize.__func__)
            def commit_snapshot(self, stage, name, value, receipts):
                path = put(self.root, "snapshots/" + stage + "/" + name + ".json",
                           {"PAYLOAD": value, "SOURCE_RECEIPTS": receipts})
                os.utime(path, (test.now.timestamp(), test.now.timestamp()))
                return {"synthetic_test_only": True}
            def load_verified_snapshot(self, stage, name):
                value = json.loads((self.root / "snapshots" / stage / (name + ".json")).read_bytes())
                return {"SNAPSHOT": value}

        class PipelineError(RuntimeError):
            def __init__(self, reason): self.reason = reason; super().__init__(reason)

        class Runner:
            def __init__(self, store):
                self.store = store
                self.client = types.SimpleNamespace(fetch_validated_once=test.current_results)
            @staticmethod
            def _abeken_v53_morning_name(key): return "v4-" + key
            @staticmethod
            def _abeken_v53_live_name(key): return "v4-live-" + key
            def run_due_predeadline(self, **kwargs):
                test.capture_calls += 1
                return {"synthetic_test_only": True, "requests": 0}
            def run_due_predeadline_predictions(self):
                return {"synthetic_test_only": True}
        Runner.run_due_predeadline.__wrapped__ = Runner.run_due_predeadline
        Runner.run_due_predeadline_predictions.__wrapped__ = Runner.run_due_predeadline_predictions
        official = types.ModuleType("g11.canonical.official_pipeline")
        official.OfficialArtifactStore, official.CanonicalRunner, official.PipelineError = Store, Runner, PipelineError
        official.result_url = lambda _: "https://www1.mbrace.or.jp/od2/K/202612/k261205.lzh"
        official.parse_result_text = lambda *_: []
        official.decode_cp932 = lambda raw: raw.decode("cp932")
        def serializable(value):
            if isinstance(value, types.SimpleNamespace): value = vars(value)
            if isinstance(value, dict): return {k: serializable(v) for k, v in value.items()}
            if isinstance(value, list): return [serializable(v) for v in value]
            return value
        official._serializable = serializable
        self.pipeline_error = PipelineError
        modules[official.__name__] = official
        p3 = types.ModuleType("g11.growth_p3.v1_1.current_runtime_v1")
        p3.snapshot_name = lambda key: "p3-" + key
        p3.live_snapshot_name = lambda key: "p3-live-" + key
        p3.publish_ready_live = self.publish_fixture_live
        p3.load_public_live_projection = self.load_fixture_live
        modules[p3.__name__] = p3
        feedlib = types.ModuleType("g11.canonical.public_app_feed")
        feedlib._abeken_public_projection = lambda *_: (None, {})
        modules[feedlib.__name__] = feedlib
        relay = types.ModuleType("g11.relay.v1")
        def no_optional_prediction(*_): raise RuntimeError("SYNTHETIC_TEST_OPTIONAL_WILD_DISABLED")
        relay._run_true_ai_morning_shadow = no_optional_prediction
        modules[relay.__name__] = relay
        for name, m in modules.items():
            parent, _, attr = name.rpartition(".")
            if parent in modules: setattr(modules[parent], attr, m)
        p = patch.dict(sys.modules, modules)
        p.start(); self.addCleanup(p.stop)

    def _saved_initial_feed(self):
        store = self.state / "rescue/store"
        hashes = {}
        for label in ("p3", "v4"):
            path = put(store, "snapshots/morning/" + label + "-" + KEY + ".json", {"synthetic_test_only": label})
            hashes[label] = digest(path.read_bytes())
        put(store, "snapshots/morning/official-day-input.json", {"PAYLOAD": {
            "OPERATIONAL_DATE_JST": DAY, "RACES": [{"operational_date": DAY, "venue_code": "01", "race_no": 1}]}})
        at = DAY + "T08:51:00+09:00"
        boundary = {k: v for k, v in self.cert.items() if k not in {"source_files", "model_files", "preserved_canonical_lock_files"}}
        boundary.update(schema="G11_SAME_DAY_RESCUE_BOUNDARY_V1", policy=missing.SCHEMA,
            official_input_sha256="c" * 64, rescued_race_count=1, unavailable_race_count=0,
            excluded_past_deadline_race_count=0, morning_authority="NOT_ESTABLISHED", wild4_shadow="NOT_ESTABLISHED")
        row = {"key": KEY, "venue_code": "01", "race": 1, "deadline_jst": DAY + "T09:05:00+09:00",
            "formal_status": "EXCLUDED", "research_eligible": False, "result_trifecta": None, "payout": None,
            "result_meta": {"result_status": "PENDING"}, "practical_hit": None, "validation_hit": None,
            "research_finance": {"status": "NOT_ELIGIBLE"}, "practical_bets": ["1-2-3"],
            "p3_production_bets": ["1-2-3"], "production_points": 1, "p3_snapshot_sha256": hashes["p3"],
            "p3_logic_id": "CURRENT_GROWTH_P3", "predeadline": None, "pre_race_v2": None,
            "best_ev": None, "best_ev_bet": None, "value_bets": None,
            "odds_captured_at_jst": None, "odds_merit": None,
            "same_day_rescue_lock": {"p3_snapshot_sha256": hashes["p3"], "v4_snapshot_sha256": hashes["v4"],
                "official_input_sha256": "c" * 64, "p3_locked_at_jst": at, "v4_locked_at_jst": at},
            "abeken_shadow": {"v53": {"morning": {"snapshot_sha256": hashes["v4"], "locked_at_jst": at,
                "practical_bets": ["1-2-3"]}, "live": None}}}
        self.feed = {"schema": "G11_PUBLIC_APP_FEED_V2", "status": "PASS", "stage": "MORNING",
            "operational_date_jst": DAY, "generated_at_jst": at, "SNAPSHOT_CLASS": "SAME_DAY_RESCUE_BOUNDARY",
            "CANONICAL_MORNING_PROMOTED": False, "RESEARCH_ELIGIBLE_AS_MORNING": False,
            "MORNING_HISTORY_BACKFILL": False, "ACCOUNTING_CLASS": "TODAY_RESCUE", "same_day_rescue": boundary,
            "counts": {"races": 1, "formal": 0, "research_samples": 0, "excluded": 1, "results": 0, "pending": 1},
            "source": {"github_sha": SOURCE, "run_id": 1}, "races": [row], "research_db": {"available": False}}
        put(self.state, "rescue/feed.json", self.feed)

    def publish_fixture_live(self, store, _morning, keys, **_kwargs):
        self.score_calls += 1
        if KEY not in keys: return {"synthetic_test_only": True, "written": 0}
        name = "p3-live-" + KEY
        target = store.root / "snapshots/predeadline" / (name + ".json")
        if not target.exists():
            store.commit_snapshot("predeadline", name, {"RACE_KEY": KEY, "FORMAL_USE": False,
                "PURCHASE_EXECUTED": False, "synthetic_test_only": True, "captured_at_jst": self.now.isoformat()}, [])
        return {"synthetic_test_only": True, "written": 1}

    def load_fixture_live(self, store, _keys):
        path = store.root / "snapshots/predeadline" / ("p3-live-" + KEY + ".json")
        if not path.exists(): return {}, {}
        captured = json.loads(path.read_bytes())["PAYLOAD"]["captured_at_jst"]
        return {KEY: {"snapshot_sha256": digest(path.read_bytes()), "captured_at_jst": captured,
            "status": "READY", "practical_bets": ["1-2-3"], "best_ev": 1, "best_ev_bet": "1-2-3",
            "value_bets": ["1-2-3"], "odds_captured_at_jst": captured, "legacy_odds_merit": None}}, {}

    def current_results(self, *_args):
        self.result_calls += 1
        if getattr(self, "results_waiting", False): raise self.pipeline_error("NIGHT_RESULTS_PENDING")
        result = types.SimpleNamespace(race_key=KEY, operational_date=DAY, venue_code="01", race_no=1,
            trifecta_popularity=1, winning_method="fixture", race_status="ESTABLISHED", refund_boats=[],
            trifecta_combination="1-2-3", trifecta_payout=100,
            trifecta_settlements=[types.SimpleNamespace(combination="1-2-3", payout=100, popularity=1)])
        return {"synthetic_test_only": True}, [result]

    def site_read(self, *_args):
        if self.accepted is None: raise AssertionError("TEST_SITE_NOT_PUBLISHED")
        return deepcopy(self.accepted), {"x-g11-source-feed-sha256": digest(self.accepted_raw),
            "x-g11-feed-sha256": digest(self.accepted_raw)}, self.accepted_raw

    def site_send(self, command, **kwargs):
        if command[0] == "node": return self.real_subprocess_run(command, **kwargs)
        self.assertEqual(command[0], "curl")
        self.assertIn(ORIGIN + "/api/g11-sync", command)
        wire = Path(command[command.index("--data-binary") + 1][1:]).read_bytes()
        value = json.loads(wire)
        self.requests.append(value)
        if value.get("SCHEMA") in {"G11_RESCUE_LIVE_DELTA_V1", "G11_RESCUE_NIGHT_DELTA_V1"}:
            self.assertEqual(value["BASE_FEED_SHA"], digest(self.accepted_raw))
            self.assertEqual(value["AUTHORITY_SHA256"], self.cert["authority_sha256"])
            out = deepcopy(self.accepted)
            out.update(value["TOP_LEVEL"])
            for change in value["RACES"]:
                next(r for r in out["races"] if r["key"] == change["RACE_KEY"]).update(change["CHANGED_FIELDS"])
            raw = canonical(out) + (b"\n" if value["SCHEMA"] == "G11_RESCUE_NIGHT_DELTA_V1" else b"")
            self.assertEqual(value["TARGET_FEED_SHA"], digest(raw))
        else:
            out, raw = value, wire
        self.accepted, self.accepted_raw = out, raw
        Path(command[command.index("--output") + 1]).write_bytes(canonical({"status": "PASS", "payload_sha256": digest(raw)}))
        return subprocess.CompletedProcess(command, 0, stdout="200")

    def run_quiet(self, function, *args, **kwargs):
        with redirect_stdout(io.StringIO()): return function(*args, **kwargs)

    def assert_scope_restored(self):
        self.assertIs(self.recovery.freeze, self.original_freeze)
        self.assertIs(self.recovery.verify_boundary, self.original_verify)
        self.assertFalse((self.state / "daily-runtime" / DAY).exists())
        self.assertEqual(missing.inventory(self.state / "store/snapshots"), {})

    def test_initial_delivery_full_checkpoint_live_night_and_rollover(self):
        self.assertEqual(live.certificate(self.state, DAY), self.cert)
        result = self.run_quiet(delivery.deliver, self.state, self.output, ORIGIN)
        self.assertEqual(result["site_get_readback"], "PASS")
        self.assertFalse(gate.eligible(self.state, DAY)["morning_complete"])
        restored = self.root / "checkpoint-restored-state"
        shutil.copytree(self.state, restored)
        self.state = restored
        self.assertTrue(gate.eligible(self.state, DAY)["ready"])
        self.now = datetime.fromisoformat(DAY + "T09:00:00+09:00")
        self.run_quiet(live.run, self.state, DAY, self.output, "2")
        self.assertEqual((self.capture_calls, self.score_calls), (1, 1))
        self.assertTrue(gate.eligible(self.state, DAY)["ready"])
        result = self.run_quiet(delivery.deliver, self.state, self.output, ORIGIN)
        self.assertEqual(result["verified_p3_live_count"], 1)
        morning = deepcopy(self.accepted["races"][0]["same_day_rescue_lock"])
        self.assert_scope_restored()
        self.now = datetime.fromisoformat(DAY + "T23:00:00+09:00")
        self.run_quiet(live.run_delayed_night, self.state, DAY, self.output, ORIGIN)
        self.assertEqual(self.result_calls, 1)
        result = self.run_quiet(delivery.deliver, self.state, self.output, ORIGIN)
        self.assertEqual(result["site_get_readback"], "PASS")
        self.assertEqual(self.accepted["stage"], "NIGHT")
        self.assertEqual(self.accepted["races"][0]["same_day_rescue_lock"], morning)
        self.assertEqual(self.accepted["counts"]["formal"], 0)
        self.now = datetime.fromisoformat("2026-12-06T01:00:00+09:00")
        self.assertTrue(gate.eligible(self.state, DAY)["ready"])
        self.run_quiet(live.run_delayed_night, self.state, DAY, self.output, ORIGIN)
        self.assertEqual(self.result_calls, 1, "saved NIGHT replay must not reacquire")
        self.assertEqual((self.capture_calls, self.score_calls), (1, 1), "NIGHT cannot predict")
        self.assert_scope_restored()

    def test_night_waiting_and_exception_restore_scope_and_keep_forecasts(self):
        self.run_quiet(delivery.deliver, self.state, self.output, ORIGIN)
        self.now = datetime.fromisoformat(DAY + "T23:00:00+09:00")
        self.results_waiting = True
        original = (self.state / "rescue/feed.json").read_bytes()
        self.run_quiet(live.run_delayed_night, self.state, DAY, self.output, ORIGIN)
        self.assertFalse((self.state / "rescue/night-feed.json").exists())
        self.assertEqual((self.state / "rescue/feed.json").read_bytes(), original)
        self.assert_scope_restored()
        with patch.object(live, "_run_delayed_night", side_effect=RuntimeError("TEST_FAULT")):
            with self.assertRaisesRegex(RuntimeError, "TEST_FAULT"):
                live.run_delayed_night(self.state, DAY, self.output, ORIGIN)
        self.assert_scope_restored()

    def test_changed_retained_lock_blocks_all_new_phase_work(self):
        retained = self.state / missing.PARENT_ROOT / PARENT_DAY
        put(retained, "store/snapshots/morning/synthetic-test-lock.json", {"tampered": True})
        for action in (lambda: gate.eligible(self.state, DAY), lambda: live.certificate(self.state, DAY),
                       lambda: live.run(self.state, DAY, self.output, "2"),
                       lambda: delivery.deliver(self.state, self.output, ORIGIN)):
            with self.assertRaisesRegex(RuntimeError, "RETAINED_PARENT_CHANGED"):
                self.run_quiet(action)
        self.assertEqual((self.capture_calls, self.score_calls, len(self.requests)), (0, 0, 0))
        self.assert_scope_restored()

    def test_rehashed_foreign_mode_does_not_bypass_missing_formal_authority(self):
        cert = dict(self.cert, bootstrap_mode="UNREVIEWED_PREVIOUS_PARENT")
        put(self.state, "rescue/boundary.json", signed(cert, "authority_sha256"))
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_UNKNOWN"):
            gate.eligible(self.state, DAY)
        with self.assertRaises(FileNotFoundError): live.certificate(self.state, DAY)
        with self.assertRaises(FileNotFoundError):
            self.run_quiet(delivery.deliver, self.state, self.output, ORIGIN)
        self.assertEqual(self.requests, [])
        self.assert_scope_restored()

    def test_isolated_model_tamper_cannot_be_published_or_saved(self):
        put(self.state / "rescue/store", self.fixture["model_name"], b"changed")
        for action in (lambda: gate.eligible(self.state, DAY),
                       lambda: delivery.deliver(self.state, self.output, ORIGIN)):
            with self.assertRaisesRegex(RuntimeError, "ISOLATED_MODELS_CHANGED"):
                self.run_quiet(action)
        self.assertEqual(self.requests, [])

    def test_saved_continuation_needs_no_new_initial_admission(self):
        with patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "",
                                   "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": ""}):
            self.assertEqual(live.certificate(self.state, DAY), self.cert)
            self.assertTrue(gate.eligible(self.state, DAY)["ready"])
        self.now = datetime.fromisoformat("2026-12-06T02:00:00+09:00")
        with self.assertRaisesRegex(RuntimeError, "CURRENT_DAY_ONLY"):
            live.run_delayed_night(self.state, DAY, self.output, ORIGIN)
        self.assert_scope_restored()


if __name__ == "__main__":
    unittest.main()
