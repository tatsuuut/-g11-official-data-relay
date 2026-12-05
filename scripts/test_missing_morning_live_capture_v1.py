"""Exact retained collector, writer, authority and receipt gates; no network.

Private implementation is loaded from hash-verified external source. Synthetic
transport supplies complete inputs and a paced ledger. The calendar clock is
mapped to the incident date for repeatable tests; original filesystem bytes and
mtimes are never rewritten. No predictor or model is invoked by these tests.
"""
import ast
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from typing import Any, Mapping, Iterable
from unittest.mock import patch
from urllib.error import HTTPError

import missing_morning_live_capture_v1 as capture
import missing_morning_rescue_v1 as missing
import predeadline_capture_window_v1 as window
import predeadline_content_retry_v1 as retry
from test_missing_morning_parent_fixture import (
    AUTHORITY_PATH, BASE_KEY, DAY, OFFICIAL_PATH, RESCUE_PATH, SOURCE,
    build_parent_state, digest, load_store_initializer, put,
)

SOURCE_ROOT = os.environ.get("G11_SAVED_PROJECTION_SOURCE_ROOT", "")
JST = timezone(timedelta(hours=9))
FORMAL = "p3/formal_invocation_adapter/v1/src/formal_p3_invocation_adapter_v1.py"
AVAILABILITY = "g11/canonical/predeadline_availability_v1.py"
BOUNDARY = "g11/canonical/daily_runtime_boundary_v1.py"
PINNED = {
    FORMAL: "cfe672cd4a27e69e0851f3277a738637a92ccf5d13b843525bc085eeac1a81af",
    AVAILABILITY: "fcf9b23a51f947a006ca7517930d359196e1d7b2fe2787932b18949bed11ca8e",
    BOUNDARY: "a7fd375c9a4f7a5c12a548458c16f1bfefcf4fc83c4c200e5c6d4705d7ce3a2e",
}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def native_parts(path):
    """Retain selected exact native bodies and their standard-library helpers."""
    module = load_store_initializer(path)
    module.__dict__.update(hashlib=hashlib, stat=stat, Any=Any, Mapping=Mapping, Iterable=Iterable)
    tree = ast.parse(path.read_bytes(), filename=str(path))
    constants = {"RECEIPT_SCHEMA", "SNAPSHOT_SCHEMA", "VERIFIED_SNAPSHOT_SCHEMA", "PREDEADLINE_EARLY_WAIT_SECONDS",
                 "DEGRADED_INTERVAL_SECONDS", "LIVE_REFUSAL_RECOVERY_CLAIM_PROVIDER"}
    functions = {"_sha", "_regular_file", "_load_json"}
    methods = {"OfficialArtifactStore": {"commit_snapshot", "load_snapshot", "load_verified_snapshot",
                                         "response_receipt", "response_bytes"},
               "CanonicalRunner": {"run_due_predeadline", "_validated_odds_only_market"}}
    selected = [ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)]
    classes = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in node.targets):
            selected.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in functions:
            selected.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in {"AcquisitionDeferred", "AcquisitionRejected"}:
            selected.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in methods:
            value = deepcopy(node)
            value.name = "Native" + node.name
            value.body = [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in methods[node.name]]
            selected.append(value); classes[node.name] = value.name
    exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])), str(path), "exec"), module.__dict__)
    for name in methods["OfficialArtifactStore"]:
        setattr(module.OfficialArtifactStore, name, getattr(module.NativeOfficialArtifactStore, name))
    module.CanonicalRunner = module.NativeCanonicalRunner
    return module


@unittest.skipUnless(SOURCE_ROOT, "supply exact external G11_SAVED_PROJECTION_SOURCE_ROOT")
class NativeMissingMorningCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.state = self.root / "state"
        wall = datetime.now(JST)
        self.now = datetime(2026,12,5,13,0,tzinfo=JST)
        self.calendar_offset = (self.now - wall).total_seconds()
        self.deadline = (self.now + timedelta(minutes=10)).replace(second=0)
        self.now = self.deadline - timedelta(minutes=10)
        self.initial_now = self.now
        self.attempts, self.sleeps, self.receipts = [], [], {}
        self.original_store_calls = 0
        self.behavior = {}
        self.log = io.StringIO()
        self.enterContext(redirect_stdout(self.log))
        self.enterContext(patch.object(missing, "clock", side_effect=lambda: self.now))
        fake_window = self.enterContext(patch.object(window, "datetime", wraps=datetime))
        fake_window.now.side_effect = lambda *_: self.now
        file_clock = self.enterContext(patch.object(retry, "datetime", wraps=datetime))
        file_clock.fromtimestamp.side_effect = lambda value, tz: datetime.fromtimestamp(value + self.calendar_offset, tz)
        self.enterContext(patch.dict(os.environ, {"G11_MISSING_MORNING_RESCUE": "true",
            "G11_MISSING_MORNING_APPROVED_SOURCE_SHA": SOURCE, "G11_URGENT_WARM_HANDOFF": "false",
            "G11_WARM_CAPTURE_REMAINING": "", "G11_WARM_FIRST_PUBLIC_READBACK": ""}))
        external = Path(SOURCE_ROOT)
        extras = {name: (external / name).read_bytes() for name in PINNED}
        for name, data in extras.items():
            self.assertEqual(PINNED[name], digest(data), "exact retained source: " + name)
        self.parent = build_parent_state(self.state,
            Path(os.environ.get("G11_AUTHORITY_TEST_MODULE", external / AUTHORITY_PATH)),
            rescue_module_path=Path(os.environ.get("G11_RESCUE_TEST_MODULE", external / RESCUE_PATH)),
            official_module_path=Path(os.environ.get("G11_OFFICIAL_TEST_MODULE", external / OFFICIAL_PATH)),
            extra_source_files=extras)
        missing.preserve_previous_night(self.state, DAY, BASE_KEY, SOURCE)
        for name in ("snapshots", "responses"):
            shutil.rmtree(self.state / "store" / name)
        put(self.state, "relay-state.json", {"OPERATIONAL_DATE_JST": DAY, "MORNING_COMPLETE": False})
        self.source = self.root / "source"; missing.restore_source(self.state, DAY, self.source)
        self.official = native_parts(self.source / OFFICIAL_PATH)
        self.enterContext(patch.dict(sys.modules))
        for name in ("g11", "g11.canonical", "g11.relay"):
            package = types.ModuleType(name); package.__path__ = []
            sys.modules[name] = package
        sys.modules["g11.canonical.official_pipeline"] = self.official
        sys.modules["g11.canonical"].official_pipeline = self.official
        daily = load_module("g11.relay.daily_runtime_authority_v1", self.source / AUTHORITY_PATH)
        sys.modules[daily.__name__] = daily; sys.modules["g11.relay"].daily_runtime_authority_v1 = daily
        recovery = load_module("g11.relay.delayed_morning_recovery_v1", self.source / RESCUE_PATH)
        sys.modules[recovery.__name__] = recovery
        sys.modules["g11.relay"].delayed_morning_recovery_v1 = recovery
        previous = deepcopy(self.parent["feed"])
        previous["transport"] = {"canonical_feed_sha256": self.parent["checkpoint"]["feed_sha256"]}
        with patch("predeadline_watchdog_v1._get", side_effect=[previous, HTTPError("fixture",404,"absent",{},None)]):
            self.cert = missing.freeze(self.state, DAY, SOURCE, self.source)
        self.store_root = self.state / "rescue/store"
        self.rows = [{"COMBINATION": f"{a}-{b}-{c}", "NORMALIZED_TEXT": "10.0", "MARKET_ODDS": 10.0}
                     for a in range(1,7) for b in range(1,7) for c in range(1,7) if len({a,b,c}) == 3]
        official = self.official
        official.parse_beforeinfo_html = lambda raw: {"synthetic_complete_input": True}
        official.parse_odds3t_html = lambda raw: deepcopy(self.rows)
        official._morning_distance_by_key = lambda payload: {t["RACE_KEY"]: 1800 for t in payload["PREDEADLINE_PLAN"]}
        availability = load_module("_native_availability", self.source / AVAILABILITY)
        availability._pipeline = lambda: official
        availability.parse_official_withdrawal = lambda raw: None
        official.PREDEADLINE_AVAILABILITY = availability
        tree = ast.parse((self.source / FORMAL).read_bytes())
        tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                     and n.name in {"FormalP3InvocationError", "_require", "_jst", "_bind_predeadline_plan"}]
        formal = types.ModuleType("_native_formal_plan")
        formal.__dict__.update(datetime=datetime, timedelta=timedelta, re=re,
            Any=object, FORMAL_GATE=types.SimpleNamespace(INDEX={"標準レースキー":0,"締切":1}))
        exec(compile(tree, str(self.source / FORMAL), "exec"), formal.__dict__)
        official.FORMAL_ADAPTER = formal
        self.plan = self.tasks(["20261205-03-06"])
        self.ledger_state = {"STOPPED":False,"DEGRADED":False,"PAUSE_UNTIL":{},
            "ODDS_STOPPED":False,"ACTIVE_REQUEST":None,"CONTENT_INVALID_COUNTS":{},"SOURCE_PAUSE_UNTIL":{}}
        owner = self
        class LiveStore(official.OfficialArtifactStore):
            @property
            def ledger(self):
                return types.SimpleNamespace(state=lambda: dict(owner.ledger_state,
                    LAST_REQUEST_AT=owner.attempts[-1][1] if owner.attempts else owner.now-timedelta(seconds=30)))
            def commit_snapshot(self, *args, **kwargs):
                owner.original_store_calls += 1
                return super().commit_snapshot(*args, **kwargs)
            def load_verified_snapshot(self, stage, name):
                if stage == "morning" and name == "official-day-input":
                    return {"SNAPSHOT":{"PAYLOAD":{"PREDEADLINE_PLAN":owner.plan,
                        "SCOPE":{"EXPECTED_RACE_COUNT":len(owner.plan)//2}}}}
                return super().load_verified_snapshot(stage, name)
        self.store = LiveStore(self.store_root)
        runner_class = official.CanonicalRunner
        for name in ("run_morning","run_morning_predictions","run_due_predeadline_predictions","run_predeadline_cycle","run_night"):
            setattr(runner_class, name, lambda *_args, **_kwargs: None)
        boundary = load_module("_native_daily_boundary", self.source / BOUNDARY)
        boundary.install_daily_boundaries(runner_class, self.source)
        self.runner = runner_class(); self.runner.store = self.store
        self.runner._formal_prediction_scope = lambda *_args, **_kwargs: ({}, {t["RACE_KEY"] for t in self.plan}, [])
        self.original_opener = lambda *_args, **_kwargs: self.fail("network is not part of this fixture")
        self.runner.client = types.SimpleNamespace(clock=lambda:self.now, fetch_validated_once=self.fetch,
                                                   opener=self.original_opener)
        self.runner.sleeper = self.sleep
        self.originals = (runner_class.run_due_predeadline, runner_class._validated_odds_only_market,
                          formal._bind_predeadline_plan, availability._payload)

    def tasks(self, keys):
        rows = [{"SOURCE_ID":kind.lower()+"-"+key,"RACE_KEY":key,"KIND":kind,
                 "DUE_AT_JST":(self.deadline-timedelta(minutes=7)).isoformat(),
                 "MUST_FINISH_BEFORE_JST":self.deadline.isoformat(),
                 "URL":f"https://www.boatrace.jp/owpc/pc/race/{kind.lower()}?hd={key[:8]}&jcd={key[9:11]}&rno={int(key[-2:])}"}
                for key in keys for kind in ("BEFOREINFO","ODDS3T")]
        return sorted(rows, key=lambda t:(t["DUE_AT_JST"],t["KIND"],t["RACE_KEY"]))

    def sleep(self, seconds):
        self.sleeps.append(seconds); self.now += timedelta(seconds=seconds)

    def fetch(self, sid, url, validator):
        self.assertIsNotNone(self.official.LIVE_REFUSAL_RECOVERY_CLAIM_PROVIDER)
        self.assertTrue(getattr(self.runner.client.opener,"_g11_response_evidence",False))
        self.attempts.append((sid,self.now))
        action = self.behavior.get(sid)
        if isinstance(action, Exception): raise action
        raw = b"synthetic complete official input"
        receipt = {"SCHEMA":self.official.RECEIPT_SCHEMA,"SOURCE_ID":sid,"URL":url,"FINAL_URL":url,
                   "HOST":"www.boatrace.jp","STATUS":"HTTP_200_BYTE_EXACT_READBACK",
                   "CAPTURED_AT_JST":self.now.isoformat(),"SHA256":digest(raw),"SIZE_BYTES":len(raw)}
        put(self.store_root,"responses/"+sid+"/response.bin",raw)
        put(self.store_root,"responses/"+sid+"/receipt.json",receipt)
        if action == "late_save": self.now = self.deadline
        return receipt, validator(raw)

    def scope(self):
        return capture.capture_scope(self.official,self.state,DAY,source_root=self.source)

    def assert_restored(self):
        self.assertEqual(self.originals, (self.official.CanonicalRunner.run_due_predeadline,
            self.official.CanonicalRunner._validated_odds_only_market,
            self.official.FORMAL_ADAPTER._bind_predeadline_plan,self.official.PREDEADLINE_AVAILABILITY._payload))
        self.assertIs(self.runner.store,self.store)
        self.assertIs(self.runner.client.opener,self.original_opener)
        self.assertIsNone(self.official.LIVE_REFUSAL_RECOVERY_CLAIM_PROVIDER)
        self.assertFalse(getattr(self.official.CanonicalRunner,"_g11_ten_minute_odds_window",False))

    def test_native_authority_and_source_writer_failure_reproduce_then_t10_capture_and_all_gates_pass(self):
        with self.assertRaisesRegex(RuntimeError,"DAILY_AUTHORITY_FILE_MISSING"):
            self.runner.run_due_predeadline(max_requests=8,early_wait_seconds=0)
        self.assertFalse(self.attempts)
        old = self.originals[0].__wrapped__(self.runner,max_requests=8,early_wait_seconds=0)
        self.assertEqual([],old["ACQUIRED"])
        with self.assertRaisesRegex(KeyError,"_write_exclusive"):
            retry._native_snapshot_write(self.store.commit_snapshot.__func__)
        before_plan = deepcopy(self.plan)
        protected = missing.inventory(self.state/"store"), missing.inventory(self.state/"missing-morning-parent")
        with self.scope() as run:
            # official_input_compatibility attempts this same window again.
            # Its unreviewed already-compiled inner view must leave ours intact.
            with window.verified_odds_window(self.official) as nested:
                self.assertFalse(nested)
                result = run(self.runner)
            self.assertEqual([t["SOURCE_ID"] for t in self.plan],result["ACQUIRED"])
            key = self.plan[0]["RACE_KEY"]
            morning = self.store.load_verified_snapshot("morning","official-day-input")
            beforeinfo = self.store.load_verified_snapshot("predeadline","beforeinfo-"+key)
            odds = self.store.load_verified_snapshot("predeadline","odds3t-"+key)
            self.assertEqual(120,len(self.runner._validated_odds_only_market(morning,odds,key)))
            bridge = {"PREDEADLINE_PLAN":self.plan,"RAW_DAY":{"rows":[[key,self.deadline.strftime("%H:%M")]]*6}}
            context = {"BEFOREINFO_CAPTURED_AT_JST":beforeinfo["SNAPSHOT"]["PAYLOAD"]["CAPTURED_AT_JST"],
                       "ODDS_CAPTURED_AT_JST":odds["SNAPSHOT"]["PAYLOAD"]["CAPTURED_AT_JST"]}
            self.assertEqual(self.plan,self.official.FORMAL_ADAPTER._bind_predeadline_plan(bridge,context,beforeinfo,odds,key)["TASKS"])
            proof = self.official.PREDEADLINE_AVAILABILITY._payload(self.plan[1],odds["SNAPSHOT"]["SOURCE_RECEIPTS"][0],
                {"WITHDRAWN_BOATS":[3],"ACTIVE_BOATS":[1,2,4,5,6]})
            self.assertFalse(proof["MODEL_INFERENCE_PERFORMED"])
            self.assertIs(self.runner.store,self.store)
        self.assert_restored(); self.assertEqual(before_plan,self.plan)
        self.assertEqual(0,self.original_store_calls)
        self.assertEqual(protected,(missing.inventory(self.state/"store"),missing.inventory(self.state/"missing-morning-parent")))
        self.assertEqual(self.cert,missing.verify_boundary(self.state/"rescue",DAY,source_root=self.source))
        with self.assertRaisesRegex(RuntimeError,"DAILY_AUTHORITY_FILE_MISSING"):
            self.runner.run_due_predeadline(max_requests=8,early_wait_seconds=0)
        with self.assertRaisesRegex(self.official.PipelineError,"ODDS_ONLY_CAPTURE_WINDOW"):
            self.runner._validated_odds_only_market(morning,odds,key)

    def test_no_get_before_t10_and_no_saved_plan_rewrite(self):
        for task in self.plan:
            for field in ("DUE_AT_JST","MUST_FINISH_BEFORE_JST"):
                task[field] = (datetime.fromisoformat(task[field])+timedelta(seconds=1)).isoformat()
        plan = deepcopy(self.plan)
        with self.scope() as run: result = run(self.runner)
        self.assertFalse(result["ACQUIRED"]); self.assertFalse(self.attempts)
        self.assertEqual(plan,self.plan); self.assert_restored()

    def test_native_cutoff_discards_late_source_and_counts_the_slot(self):
        sid = self.plan[0]["SOURCE_ID"]; self.behavior[sid] = "late_save"
        with self.scope() as run: result = run(self.runner)
        self.assertFalse(result["ACQUIRED"])
        self.assertEqual([sid],result["LATE_CAPTURED"])
        self.assertEqual({sid},retry.charged_sources(result))
        self.assertFalse((self.store_root/"snapshots/predeadline"/(sid+".json")).exists())
        self.assertIsNotNone(self.store.response_receipt(sid)); self.assert_restored()

    def test_five_tied_races_keep_eight_total_sources_and_three_complete_pairs(self):
        self.plan = self.tasks([f"20261205-{venue:02d}-06" for venue in range(1,6)])
        with self.scope() as run: result = run(self.runner)
        self.assertEqual(8,len(result["ACQUIRED"])); self.assertEqual(8,len(self.attempts))
        names = set(result["ACQUIRED"])
        self.assertEqual(3,sum(all(kind+"-"+key in names for kind in ("beforeinfo","odds3t"))
            for key in {t["RACE_KEY"] for t in self.plan}))
        self.assertTrue(all(seconds >= 15 for seconds in self.sleeps))
        self.assert_restored()

    def test_unknown_window_or_bad_boundary_fail_before_acquisition(self):
        with patch.object(window,"ODDS_WINDOW_SHA","0"*64):
            with self.assertRaisesRegex(RuntimeError,"RECEIPT_WINDOW_SOURCE"):
                with self.scope(): pass
        self.assertFalse(self.attempts); self.assert_restored()
        boundary = self.state/"rescue/boundary.json"
        value=json.loads(boundary.read_bytes());value["runtime_source_sha"]="0"*40
        boundary.write_text(json.dumps(value))
        with self.assertRaises(RuntimeError):
            with self.scope(): pass
        self.assertFalse(self.attempts); self.assert_restored()

    def test_body_exception_restores_globals_store_and_invalidates_capture(self):
        with self.assertRaisesRegex(RuntimeError,"synthetic projection failed"):
            with self.scope() as run:
                run(self.runner)
                raise RuntimeError("synthetic projection failed")
        self.assert_restored()
        with self.assertRaisesRegex(RuntimeError,"ONE_CAPTURE_PER_SCOPE"): run(self.runner)

    def test_unknown_wrapper_budget_and_duplicate_capture_are_rejected(self):
        original=self.official.CanonicalRunner.run_due_predeadline
        @wraps(original)
        def unknown(*args,**kwargs): return original(*args,**kwargs)
        with patch.object(self.official.CanonicalRunner,"run_due_predeadline",unknown):
            with self.assertRaisesRegex(RuntimeError,"COLLECTOR_BOUNDARY"):
                with self.scope(): pass
        with self.scope() as run:
            with self.assertRaisesRegex(RuntimeError,"BOUNDED_NOWAIT"):run(self.runner,max_requests=9)
            with self.assertRaisesRegex(RuntimeError,"INITIAL_EIGHT_SLOTS"):run(self.runner,max_requests=2)
            run(self.runner)
            with self.assertRaisesRegex(RuntimeError,"ONE_CAPTURE_PER_SCOPE"):run(self.runner)
        self.assert_restored()

    def test_host_stop_and_http_refusal_keep_native_no_retry_policy(self):
        self.ledger_state["STOPPED"]=True
        with self.scope() as run: stopped=run(self.runner)
        self.assertFalse(self.attempts);self.assertFalse(stopped["ACQUIRED"])
        self.ledger_state["STOPPED"]=False
        self.behavior={t["SOURCE_ID"]:self.official.PipelineError("HTTP_403") for t in self.plan}
        with self.scope() as run: refused=run(self.runner)
        self.assertEqual(2,len(self.attempts));self.assertFalse(refused["ACQUIRED"])
        self.assertEqual(1,len(refused["RETRYABLE_FAILURES"]));self.assertEqual(1,len(refused["UNAVAILABLE"]))
        self.assert_restored()

    def test_all_three_native_receipt_gates_reject_early_and_cutoff_times(self):
        with self.scope() as run:
            run(self.runner)
            key=self.plan[0]["RACE_KEY"]
            morning=self.store.load_verified_snapshot("morning","official-day-input")
            beforeinfo=self.store.load_verified_snapshot("predeadline","beforeinfo-"+key)
            odds=self.store.load_verified_snapshot("predeadline","odds3t-"+key)
            bridge={"PREDEADLINE_PLAN":self.plan,"RAW_DAY":{"rows":[[key,self.deadline.strftime("%H:%M")]]*6}}
            for at in (self.initial_now-timedelta(seconds=1),self.deadline):
                altered=deepcopy(odds)
                altered["SNAPSHOT"]["SOURCE_RECEIPTS"][0]["CAPTURED_AT_JST"]=at.isoformat()
                altered["SNAPSHOT"]["PAYLOAD"]["CAPTURED_AT_JST"]=at.isoformat()
                with self.assertRaisesRegex(self.official.PipelineError,"ODDS_ONLY_CAPTURE_WINDOW"):
                    self.runner._validated_odds_only_market(morning,altered,key)
                context={"BEFOREINFO_CAPTURED_AT_JST":at.isoformat(),"ODDS_CAPTURED_AT_JST":at.isoformat()}
                with self.assertRaisesRegex(self.official.FORMAL_ADAPTER.FormalP3InvocationError,"P07_PREDEADLINE_FRESHNESS_BINDING"):
                    self.official.FORMAL_ADAPTER._bind_predeadline_plan(bridge,context,beforeinfo,altered,key)
                with self.assertRaisesRegex(self.official.PipelineError,"AVAILABILITY_OFFICIAL_RECEIPT_BINDING"):
                    self.official.PREDEADLINE_AVAILABILITY._payload(self.plan[1],altered["SNAPSHOT"]["SOURCE_RECEIPTS"][0],
                        {"WITHDRAWN_BOATS":[3],"ACTIVE_BOATS":[1,2,4,5,6]})
        self.assert_restored()

    def test_explicit_same_run_warm_budget_waits_once_only_for_remaining_two_slots(self):
        for task in self.plan:
            for field in ("DUE_AT_JST","MUST_FINISH_BEFORE_JST"):
                task[field]=(datetime.fromisoformat(task[field])+timedelta(seconds=30)).isoformat()
        with patch.dict(os.environ,{"GITHUB_RUN_ID":"12345","G11_WARM_FIRST_PUBLIC_READBACK":"12345",
                                    "G11_WARM_CAPTURE_REMAINING":"2"}):
            with self.scope() as run:
                with self.assertRaisesRegex(RuntimeError,"WARM_REMAINDER_BINDING"):
                    run(self.runner,max_requests=8)
                result=run(self.runner,max_requests=2)
        self.assertEqual(2,len(result["ACQUIRED"]));self.assertEqual(2,len(self.attempts))
        self.assertEqual([30.0,15.0],self.sleeps)
        self.assertEqual(self.initial_now+timedelta(seconds=30),self.attempts[0][1])
        self.assertIn('WAIT_FOR_WARM_DUE',self.log.getvalue());self.assert_restored()


if __name__ == "__main__": unittest.main()
