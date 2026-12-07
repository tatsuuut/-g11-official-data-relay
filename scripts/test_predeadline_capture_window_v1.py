"""Replay reviewed acquisition functions with synthetic transport, never a forecast."""
import ast
import copy
from contextlib import nullcontext
from datetime import datetime,timedelta
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import types
import unittest
from typing import Any,Mapping
from unittest.mock import Mock, patch

import predeadline_capture_window_v1 as window
import predeadline_content_retry_v1 as retry
import test_predeadline_content_retry_v1 as old
from critical_saved_publication_v1 import capture_boundary_delay

DAY='2026-11-14'
NOW=datetime.fromisoformat(DAY+'T12:00:00+09:00')
KEY='20261114-20-06'
DEADLINE=NOW+timedelta(minutes=10)


def task(kind='BEFOREINFO'):
    return {'SOURCE_ID':kind.lower()+'-'+KEY,'RACE_KEY':KEY,'KIND':kind,
        'DUE_AT_JST':(DEADLINE-timedelta(minutes=7)).isoformat(),
        'MUST_FINISH_BEFORE_JST':DEADLINE.isoformat(),
        'URL':'https://www.boatrace.jp/fixture'}


def actual_formal_binding():
    root=Path(os.environ.get('G11_RETRY_SOURCE_ROOT',Path(__file__).resolve().parents[1]/'.g11-private'))
    path=root/'p3/formal_invocation_adapter/v1/src/formal_p3_invocation_adapter_v1.py'
    code=ast.parse(path.read_text())
    names={'FormalP3InvocationError','_require','_jst','_bind_predeadline_plan'}
    code.body=[n for n in code.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names]
    module=types.ModuleType('actual_formal_invocation_binding')
    module.__dict__.update(Any=Any,Mapping=Mapping,re=re,datetime=datetime,timedelta=timedelta,
        FORMAL_GATE=types.SimpleNamespace(INDEX={'標準レースキー':0,'締切':1}))
    exec(compile(code,str(path),'exec'),module.__dict__)
    return module


class SourceSaveCutoffTests(unittest.TestCase):
    def setUp(self):
        self.fixture = old.RetryTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def native_snapshot_store(self):
        path = Path(inspect.getsourcefile(self.fixture.original))
        parsed = ast.parse(path.read_text())
        native = next(node for node in parsed.body if isinstance(node, ast.ClassDef)
                      and node.name == 'OfficialArtifactStore')
        method = next(node for node in native.body if isinstance(node, ast.FunctionDef)
                      and node.name == 'commit_snapshot')
        natives = [node for node in parsed.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_write_exclusive', '_fsync_directory')]
        parsed.body = natives + [ast.ClassDef(name='Store', bases=[], keywords=[],
                                              body=[method], decorator_list=[])]
        scope = dict(Any=Any, Path=Path, os=os, re=__import__('re'),
                     Mapping=dict, Iterable=list, _require=old.require, _regular_file=Path.is_file,
                     RECEIPT_SCHEMA='receipt', SNAPSHOT_SCHEMA='snapshot',
                     _json_bytes=lambda value: json.dumps(value, sort_keys=True).encode(),
                     _sha=lambda data: hashlib.sha256(data).hexdigest())
        exec(compile(ast.fix_missing_locations(parsed), str(path), 'exec'), scope)
        return scope['Store']()

    def test_date_aware_batch_keeps_timely_race_when_native_save_crosses_cutoff(self):
        self.fixture.setup_paced_day()
        # Wall time controls the real filesystem timestamps. The synthetic
        # race clock advances during receipt verification to reproduce 11:35.
        self.fixture.now = max(datetime.now(old.JST), datetime(2026, 12, 4, 11, 34, tzinfo=old.JST))
        self.fixture.now = self.fixture.now.replace(microsecond=0) + timedelta(minutes=1)
        day = self.fixture.now.strftime('%Y%m%d')
        self.fixture.prior_start = self.fixture.now - timedelta(minutes=1)
        target, following = day + '-18-03', day + '-02-03'
        end = self.fixture.now + timedelta(seconds=1)
        self.fixture.plan = []
        for key, cutoff in ((target, end), (following, end + timedelta(minutes=3))):
            for kind in ('BEFOREINFO', 'ODDS3T'):
                task = self.fixture.task(kind, key)
                task.update(DUE_AT_JST=(cutoff-timedelta(minutes=7)).isoformat(),
                            MUST_FINISH_BEFORE_JST=cutoff.isoformat())
                self.fixture.plan.append(task)
                self.fixture.responses[task['SOURCE_ID']] = ['complete']

        store = self.native_snapshot_store()
        store.root = self.fixture.root
        store.ledger = self.fixture.runner.store.ledger
        store.load_verified_snapshot = self.fixture.runner.store.load_verified_snapshot
        self.fixture.runner.store = store
        receipts = {}
        def read_receipt(name):
            if name == self.fixture.plan[0]['SOURCE_ID'] and name in receipts:
                self.fixture.now = end
            return receipts.get(name)
        def fetch(name, url, validator):
            receipt, payload = self.fixture.fetch(name, url, validator)
            receipts[name] = dict(receipt, SCHEMA='receipt', SOURCE_ID=name, SHA256='f'*64)
            return receipts[name], payload
        store.response_receipt = read_receipt
        self.fixture.runner.client.fetch_validated_once = fetch
        collected = self.fixture.run_capture()
        late = [row['SOURCE_ID'] for row in self.fixture.plan[:2]]
        good = [row['SOURCE_ID'] for row in self.fixture.plan[2:]]
        self.assertEqual(late, collected['MISSED'])
        self.assertEqual(late[:1], collected['LATE_CAPTURED'])
        self.assertEqual(good, collected['ACQUIRED'])
        self.assertIn(late[0], receipts)
        self.assertEqual([late[0], *good], [sid for sid, _ in self.fixture.attempts])
        root = self.fixture.root / 'snapshots/predeadline'
        self.assertEqual(set(good), {p.stem for p in root.iterdir()})
        original = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()}
        repeated = self.fixture.run_capture()
        self.assertFalse(repeated['ACQUIRED'])
        self.assertEqual(original, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()})
        self.assertEqual({'snapshots'}, {p.name for p in self.fixture.root.iterdir()})

    def test_withdrawal_that_expires_during_raw_readback_is_local_to_its_source(self):
        if 'PREDEADLINE_AVAILABILITY' not in self.fixture.original.__code__.co_names:
            self.skipTest('legacy collector predates availability receipts')
        self.fixture.setup_paced_day()
        root = Path(inspect.getsourcefile(self.fixture.original)).parent
        path = root / 'predeadline_availability_v1.py'
        module = types.ModuleType('native_availability')
        exec(compile(path.read_text(), str(path), 'exec'), module.__dict__)
        cutoff = datetime.fromisoformat(self.fixture.plan[1]['MUST_FINISH_BEFORE_JST'])
        self.fixture.runner.store.response_bytes = lambda source: self.fixture.sleep((cutoff-self.fixture.now).total_seconds())
        helper = self.fixture.original.__globals__['PREDEADLINE_AVAILABILITY']
        withdrawal = {'WITHDRAWN_BOATS': [3]}
        self.fixture.responses = {r['SOURCE_ID']: ['complete'] for r in self.fixture.plan}
        # The beforeinfo source already exists. No reader should replace it.
        first = self.fixture.root / 'snapshots/predeadline' / (self.fixture.plan[0]['SOURCE_ID'] + '.json')
        first.write_bytes(b'{"retained":true}')
        with patch.object(module, '_pipeline', return_value=types.SimpleNamespace(
                _require=old.require, _parse_jst=datetime.fromisoformat)), \
                patch.object(module, '_payload', return_value={'CAPTURED_AT_JST': self.fixture.now.isoformat(),
                             'MUST_FINISH_BEFORE_JST': cutoff.isoformat()}), \
                patch.object(module, 'parse_official_withdrawal', return_value=withdrawal), \
                patch.object(helper, 'parse_odds_source', return_value={'AVAILABILITY': withdrawal}), \
                patch.object(helper, 'save', side_effect=module.save, create=True):
            collected = retry._restricted_collector(self.fixture.original, None, None, isolate_late=True)(
                self.fixture.runner, max_requests=8, early_wait_seconds=0)
        self.assertEqual([self.fixture.plan[1]['SOURCE_ID']], collected['MISSED'])
        self.assertFalse(collected['ACQUIRED'])
        self.assertFalse(collected['UNAVAILABLE'])
        self.assertEqual([first], list(first.parent.iterdir()))
        self.assertEqual(b'{"retained":true}', first.read_bytes())

    def test_cutoff_during_exclusive_write_removes_only_its_own_unadmitted_file(self):
        cutoff = datetime.now(old.JST) + timedelta(minutes=1)
        path = self.fixture.root / 'snapshots/predeadline' / (self.fixture.plan[0]['SOURCE_ID'] + '.json')
        clock = Mock(return_value=cutoff-timedelta(seconds=1))
        def write(target, data):
            with target.open('xb') as handle:
                handle.write(data)
            clock.return_value = cutoff
        def guarded(writer):
            return retry._write_source_before_cutoff(path, b'native', writer, lambda _parent: None,
                                                   cutoff, clock)
        with self.assertRaises(retry._SourceSaveExpired):
            guarded(write)
        self.assertFalse(path.exists())
        clock.return_value = cutoff-timedelta(seconds=1)
        def swapped(target, data):
            write(target, data)
            foreign = path.with_suffix('.foreign')
            foreign.write_bytes(b'concurrent owner')
            os.replace(foreign, path)
        with self.assertRaisesRegex(RuntimeError, 'OWNERSHIP_CONFLICT'):
            guarded(swapped)
        self.assertEqual(b'concurrent owner', path.read_bytes())

    def test_filesystem_mtime_that_authority_rounds_to_cutoff_is_not_admitted(self):
        cutoff = datetime.now(old.JST).replace(microsecond=0) + timedelta(minutes=1)
        path = self.fixture.root / 'snapshots/predeadline' / (self.fixture.plan[0]['SOURCE_ID'] + '.json')
        near = int(cutoff.timestamp()) * 1_000_000_000 - 1
        def write(target, data):
            with target.open('xb') as handle:
                handle.write(data)
            os.utime(path, ns=(near, near))
        with self.assertRaises(retry._SourceSaveExpired):
            retry._write_source_before_cutoff(path, b'timely receipt', write, lambda _parent: None,
                                              cutoff, lambda: cutoff-timedelta(seconds=1))
        self.assertFalse(path.exists())

    def test_expired_received_source_spends_the_last_capture_slot(self):
        late = self.fixture.plan[0]['SOURCE_ID']
        self.fixture.responses[late] = ['late']
        self.fixture.plan[1]['MUST_FINISH_BEFORE_JST'] = (self.fixture.now+timedelta(minutes=12)).isoformat()
        capture = retry._restricted_collector(self.fixture.original, None, None, isolate_late=True)
        result = capture(self.fixture.runner, max_requests=1, early_wait_seconds=0)
        self.assertEqual([late], result['MISSED'])
        self.assertEqual([late], result['LATE_CAPTURED'])
        self.assertEqual([], result['ACQUIRED'])
        self.assertEqual([late], [sid for sid, _ in self.fixture.attempts])

    def test_late_receipt_is_missed_and_existing_store_conflict_still_fails_closed(self):
        late = self.fixture.plan[0]['SOURCE_ID']
        self.fixture.responses[late] = ['late']
        capture = retry._restricted_collector(self.fixture.original, None, None, isolate_late=True)
        result = capture(self.fixture.runner, max_requests=2, early_wait_seconds=0)
        self.assertIn(late, result['MISSED'])
        self.assertFalse(self.fixture.writes)
        self.assertEqual(len(self.fixture.attempts), 1)
        path = self.fixture.root / 'snapshots/predeadline' / (late + '.json')
        path.write_bytes(b'original')
        store = self.native_snapshot_store()
        store.root = self.fixture.root
        receipt = {'SCHEMA': 'receipt', 'SOURCE_ID': late, 'SHA256': 'a'*64}
        store.response_receipt = lambda _: receipt
        scoped = retry._TimelySourceStore(store, self.fixture.now+timedelta(minutes=1), lambda: self.fixture.now)
        with self.assertRaisesRegex(old.PipelineError, 'SNAPSHOT_IDEMPOTENCY_CONFLICT'):
            scoped.commit_snapshot('predeadline', late, {}, [receipt])
        self.assertEqual(b'original', path.read_bytes())


class CompletedPairHandoffTests(unittest.TestCase):
    def test_tokuyama_6_earlier_complete_pair_remains_urgent_after_nearby_pairs(self):
        # Real capture order/deadlines from run 47032061605; pacing stub uses 30s.
        fixture = old.RetryTests(methodName="runTest")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.setup_paced_day(degraded=True)
        fixture.now = datetime.fromisoformat('2026-12-03T13:05:11+09:00')
        fixture.prior_start = fixture.now - timedelta(seconds=30)
        fixture.plan = []
        for key, minute in [('20261203-18-06', 10), ('20261203-06-07', 13),
                            ('20261203-05-07', 15), ('20261203-21-10', 17)]:
            end = fixture.now.replace(minute=minute, second=0)
            for kind in ('BEFOREINFO', 'ODDS3T'):
                row = fixture.task(kind, key)
                row.update(DUE_AT_JST=(end-timedelta(minutes=7)).isoformat(),
                           MUST_FINISH_BEFORE_JST=end.isoformat())
                fixture.plan.append(row)
                fixture.responses[row['SOURCE_ID']] = ['complete']
        with patch.dict(os.environ, {'G11_URGENT_WARM_HANDOFF':'true'}):
            first = retry.collect_with_retry(fixture.original, fixture.runner, max_requests=8,
                early_wait_seconds=0, early_capture=True)
        self.assertEqual(first['ACQUIRED'], [row['SOURCE_ID'] for row in fixture.plan[:6]])
        self.assertEqual(first['WARM_REMAINING'], 2)
        self.assertEqual(fixture.now, datetime.fromisoformat('2026-12-03T13:07:41+09:00'))
        report = next(json.loads(line.split('=', 1)[1]) for line in fixture.log.getvalue().splitlines()
                      if 'URGENT_PAIR_PUBLICATION_HANDOFF' in line)
        self.assertEqual(report['race_key'], '20261203-18-06')
        fixture.sleep(retry.HANDOFF_SETUP_SECONDS)
        with patch.dict(os.environ, {'G11_URGENT_WARM_HANDOFF':'false',
                                    'G11_WARM_CAPTURE_REMAINING':'2'}):
            second = retry.collect_with_retry(fixture.original, fixture.runner, max_requests=2,
                early_wait_seconds=0, early_capture=True)
        self.assertEqual(second['ACQUIRED'], [row['SOURCE_ID'] for row in fixture.plan[6:]])
        self.assertEqual([sid for sid, _ in fixture.attempts], [row['SOURCE_ID'] for row in fixture.plan])
        self.assertLess(fixture.now, datetime.fromisoformat(fixture.plan[-1]['MUST_FINISH_BEFORE_JST']))


class EarlyAcquisitionTests(unittest.TestCase):
    def host_fixture(self, seconds):
        fixture = self.f
        fixture.now = datetime.fromisoformat('2026-11-18T14:14:00+09:00')
        fixture.guard_state = {'STOPPED': False, 'PAUSE_UNTIL': {}}
        fixture.runner.store.ledger = types.SimpleNamespace(state=lambda: fixture.guard_state)
        fixture.runner.store.response_receipt = lambda source: None
        release = fixture.now + timedelta(seconds=seconds)
        key = '20261118-18-12'
        for task in fixture.plan:
            task.update(RACE_KEY=key, SOURCE_ID=task['KIND'].lower()+'-'+key,
                        DUE_AT_JST='2026-11-18T14:14:00+09:00', MUST_FINISH_BEFORE_JST='2026-11-18T14:21:00+09:00')
        self.complete()
        fetch = fixture.fetch
        def admitted(*args):
            if fixture.now < release:
                raise old.Deferred(release,'HOST_PAUSED')
            return fetch(*args)
        fixture.runner.client.fetch_validated_once = admitted
        return release

    def test_recent_host_release_resumes_original_capture_once_with_real_times(self):
        release = self.host_fixture(90)
        result = self.collect()
        self.assertIsNone(result['DEFERRED'])
        self.assertEqual(len(result['ACQUIRED']),2)
        self.assertEqual(self.f.sleeps,[90])
        self.assertTrue(all(at == release for _,at in self.f.attempts+self.f.writes))

    def test_expiring_open_fallback_does_not_wait_for_national_release(self):
        self.host_fixture(120)
        later = [dict(t) for t in self.f.plan]
        for task in self.f.plan:
            end = self.f.now + timedelta(seconds=100)
            task.update(DUE_AT_JST=(end-timedelta(minutes=7)).isoformat(),
                        MUST_FINISH_BEFORE_JST=end.isoformat())
        for task in later:
            key = '20261118-17-02'
            task.update(RACE_KEY=key, SOURCE_ID=task['KIND'].lower()+'-'+key)
        self.f.plan.extend(later)
        result = self.collect()
        self.assertEqual(result['DEFERRED']['REASON'], 'HOST_PAUSED')
        self.assertEqual(self.f.writes, [])
        self.assertEqual(self.f.sleeps, [])
        self.assertIn(self.f.plan[0]['SOURCE_ID'], [r['SOURCE_ID'] for r in result['TASK_DEFERRED']])

    def test_403_in_one_venue_keeps_the_earlier_input_and_another_venues_saved_pair(self):
        release = self.host_fixture(1800)
        first, denied = [row['SOURCE_ID'] for row in self.f.plan]
        # Real host rejection belongs to beforeinfo, after an earlier good source.
        self.f.plan.reverse()
        first, denied = denied, first
        later = [dict(row, RACE_KEY='20261118-01-09', SOURCE_ID=row['KIND'].lower()+'-20261118-01-09')
                 for row in self.f.plan]
        self.f.plan.extend(later)
        cached = {row['SOURCE_ID'] for row in later}
        self.f.runner.store.response_receipt = lambda source: {} if source in cached else None
        self.complete()
        seen = []
        def admitted(source, *args):
            seen.append(source)
            if source == denied:
                self.f.guard_state['PAUSE_UNTIL']['www.boatrace.jp'] = release
                raise old.PipelineError('HTTP_403')
            return self.f.fetch(source, *args)
        self.f.runner.client.fetch_validated_once = admitted
        result = self.collect()
        self.assertEqual([first, *(r['SOURCE_ID'] for r in later)], result['ACQUIRED'])
        self.assertEqual(result['DEFERRED']['REASON'], 'HOST_PAUSED')
        self.assertEqual([first, denied, *(r['SOURCE_ID'] for r in later)], seen)
        self.assertEqual(self.f.sleeps, [])

    def test_stopped_ledger_never_starts_missing_sources_but_processes_saved_receipts(self):
        self.host_fixture(1800)
        first, second = [row['SOURCE_ID'] for row in self.f.plan]
        self.f.guard_state['STOPPED'] = True
        self.f.runner.store.response_receipt = lambda sid: {} if sid == second else None
        def cached_only(source, *args):
            self.assertEqual(source, second)
            return self.f.fetch(source, *args)
        self.f.runner.client.fetch_validated_once = cached_only
        result = self.collect()
        self.assertEqual(result['ACQUIRED'], [second])
        self.assertEqual(result['DEFERRED'], {'REASON': 'PIPELINE_STOPPED'})
        self.assertEqual([r['SOURCE_ID'] for r in result['TASK_DEFERRED']], [first])
        self.assertFalse(self.f.sleeps)
        self.f.now = datetime.fromisoformat('2026-11-18T14:21:00+09:00')
        self.assertEqual(self.collect()['MISSED'], [first])
        self.assertEqual(len(self.f.writes), 1)

    def test_verified_midbatch_stop_returns_partial_and_unknown_error_still_fails(self):
        self.host_fixture(1800)
        first, last = [row['SOURCE_ID'] for row in self.f.plan]
        def interrupted(source, *args):
            if source == last:
                self.f.guard_state['STOPPED'] = True
                raise old.PipelineError('PIPELINE_STOPPED')
            return self.f.fetch(source, *args)
        self.f.runner.client.fetch_validated_once = interrupted
        result = self.collect()
        self.assertEqual((result['ACQUIRED'], result['DEFERRED']), ([first], {'REASON':'PIPELINE_STOPPED'}))
        self.f.guard_state['STOPPED'] = False
        self.f.runner.client.fetch_validated_once = lambda *_: (_ for _ in ()).throw(old.PipelineError('PIPELINE_STOPPED'))
        with self.assertRaisesRegex(old.PipelineError, 'PIPELINE_STOPPED'):
            self.collect()

    def test_long_host_pause_is_kept_and_late_wakeup_does_not_capture(self):
        self.host_fixture(30*60)
        result = self.collect()
        self.assertEqual(result['DEFERRED']['REASON'],'HOST_PAUSED')
        self.assertEqual(self.f.sleeps+self.f.attempts,[])
        self.host_fixture(90)
        self.f.runner.sleeper = lambda seconds: self.f.sleep(seconds+600)
        self.assertFalse(self.collect()['ACQUIRED'])
        self.assertFalse(self.f.attempts)

    def setUp(self):
        fixture=old.RetryTests(methodName='runTest');fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.now=NOW;fixture.plan=[task(k) for k in ('BEFOREINFO','ODDS3T')]
        self.f=fixture;self.plan=copy.deepcopy(fixture.plan)

    def collect(self):
        return retry.collect_with_retry(self.f.original,self.f.runner,
            max_requests=8,early_wait_seconds=0,early_capture=True)

    def complete(self):
        self.f.responses={t['SOURCE_ID']:['complete'] for t in self.f.plan}

    def test_no_request_before_ten_minutes_then_real_timestamp_is_preserved(self):
        self.complete();self.f.now=NOW-timedelta(seconds=1)
        self.assertEqual([],self.collect()['ACQUIRED']);self.assertFalse(self.f.attempts)
        self.f.now=NOW
        self.assertEqual(2,len(self.collect()['ACQUIRED']))
        self.assertTrue(all(at==NOW for _,at in self.f.attempts+self.f.writes))
        self.assertEqual(self.plan,self.f.plan)

    def test_unpublished_pair_retries_after_existing_pause_without_backdating(self):
        result=self.collect()
        self.assertEqual(2,len(result['ACQUIRED']))
        self.assertEqual([30],self.f.sleeps);self.assertEqual(4,len(self.f.attempts))
        self.assertTrue(all(at==NOW+timedelta(seconds=30) for _,at in self.f.writes))
        self.assertEqual(self.plan,self.f.plan)

    def test_partial_pair_preserves_saved_source_and_only_refetches_missing_member(self):
        before,odds=(t['SOURCE_ID'] for t in self.f.plan)
        self.f.responses[before]=['complete']
        self.assertEqual([before],self.collect()['ACQUIRED'])
        path=self.f.root/'snapshots/predeadline'/f'{before}.json'
        raw=path.read_bytes();self.assertEqual([],self.f.sleeps)
        self.f.now+=timedelta(seconds=40)
        self.assertEqual([odds],self.collect()['ACQUIRED'])
        self.assertEqual(raw,path.read_bytes())
        self.assertEqual(1,sum(s==before for s,_ in self.f.attempts))

    def test_permanently_unpublished_values_are_never_saved_or_filled(self):
        self.f.responses={t['SOURCE_ID']:['reject'] for t in self.f.plan}
        self.assertEqual([],self.collect()['ACQUIRED'])
        self.assertEqual(4,len(self.f.attempts));self.assertFalse(self.f.writes)

    def test_existing_http_failure_policy_is_retained(self):
        for error in ('HTTP_403','HTTP_429','HTTP_5XX','TIMEOUT'):
            with self.subTest(error=error):
                self.f.responses={t['SOURCE_ID']:[old.PipelineError(error)] for t in self.f.plan}
                self.f.attempts.clear();self.f.counts.clear();self.f.sleeps.clear()
                result=self.collect()
                self.assertEqual([],result['ACQUIRED']);self.assertFalse(self.f.sleeps)

    def test_cutoff_blocks_even_a_complete_response(self):
        self.complete();self.f.now=DEADLINE
        self.assertEqual([],self.collect()['ACQUIRED']);self.assertFalse(self.f.attempts)
        self.f.now=NOW
        original=self.f.runner.client.fetch_validated_once
        def late(*args):
            self.f.now=DEADLINE
            return original(*args)
        self.f.runner.client.fetch_validated_once=late
        with self.assertRaisesRegex(old.PipelineError,'PREDEADLINE_CAPTURE_LATE'):self.collect()
        self.assertFalse(self.f.writes)

    def test_existing_authority_boundary_is_rechecked_for_both_attempts(self):
        self.f.install_actual_boundary();calls=[]
        daily=types.SimpleNamespace(verify_runtime=lambda *a,**k:calls.append('runtime'),
            verify_locks=lambda *a,**k:calls.append(a[2]))
        with patch.dict('sys.modules',{'g11.relay':types.SimpleNamespace(daily_runtime_authority_v1=daily)}):
            self.assertEqual(2,len(self.collect()['ACQUIRED']))
        self.assertEqual(['runtime','MORNING','PREDEADLINE']*2,calls)

    def test_actual_nowait_wrapper_and_context_restore_unchanged_bindings(self):
        self.complete();module=types.ModuleType('g11.canonical.official_pipeline')
        module.CanonicalRunner=self.f.Runner
        self.f.Runner._g11_ten_minute_odds_window=True
        original=self.f.Runner.run_due_predeadline
        with patch.dict('sys.modules',{'g11.canonical.official_pipeline':module}):
            with retry.bounded_content_retry(early_capture=True):
                result=self.f.runner.run_due_predeadline(max_requests=8,early_wait_seconds=0)
        self.assertEqual(2,len(result['ACQUIRED']))
        self.assertIs(original,self.f.Runner.run_due_predeadline)

    def test_only_due_assignment_changes_in_the_reviewed_first_attempt(self):
        import builtins,textwrap,inspect
        source=[];compiler=builtins.compile
        def record(value,*args,**kwargs):
            if isinstance(value,str):source.append(value)
            return compiler(value,*args,**kwargs)
        with patch('builtins.compile',record):
            retry._restricted_collector(self.f.original,None,None,early_capture=True)
        tree=ast.parse(source[-1]);fn=tree.body[0]
        class RemoveDue(ast.NodeTransformer):
            def visit_Assign(self,n):
                if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='_capture_due':
                    return None
                return n
        transformed=RemoveDue().visit(tree)
        original=ast.parse(textwrap.dedent(inspect.getsource(self.f.original)))
        self.assertEqual(ast.dump(original),ast.dump(transformed))


class ScheduleTests(unittest.TestCase):
    def test_alignment_uses_ten_minute_boundary_from_unchanged_seven_minute_plan(self):
        self.assertEqual(30,capture_boundary_delay([task()],set(),NOW-timedelta(seconds=30)))
        self.assertEqual(0,capture_boundary_delay([task()],set(),NOW))
        self.assertEqual(DEADLINE-timedelta(minutes=7),datetime.fromisoformat(task()['DUE_AT_JST']))

    def test_legacy_day_keeps_seven_minute_start_and_other_windows_fail(self):
        due=datetime.fromisoformat('2026-11-13T12:03:00+09:00');end=due+timedelta(minutes=7)
        self.assertEqual(due,window.effective_due(due,end))
        for delta in (6,8,10):
            with self.assertRaises(ValueError):window.effective_due(DEADLINE-timedelta(minutes=delta),DEADLINE)


class VerifiedMarketTests(unittest.TestCase):
    def setUp(self):
        root=Path(os.environ.get('G11_RETRY_SOURCE_ROOT',Path(__file__).resolve().parents[1]/'.g11-private'))
        path=root/'g11/canonical/official_pipeline.py';code=ast.parse(path.read_text())
        cls=next(n for n in code.body if isinstance(n,ast.ClassDef) and n.name=='CanonicalRunner')
        method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_validated_odds_only_market')
        code.body=[ast.ClassDef(name='Runner',bases=[],keywords=[],body=[method],decorator_list=[])];ast.fix_missing_locations(code)
        self.rows=[{'COMBINATION':f'{a}-{b}-{c}','NORMALIZED_TEXT':'10.0','MARKET_ODDS':10.0}
            for a in range(1,7) for b in range(1,7) for c in range(1,7) if len({a,b,c})==3]
        ns={'Any':Any,'Mapping':Mapping,'re':re,'timedelta':timedelta,
            '_require':old.require,'_parse_jst':datetime.fromisoformat,'RECEIPT_SCHEMA':'RECEIPT',
            'parse_odds3t_html':lambda data:copy.deepcopy(self.rows)}
        exec(compile(code,str(path),'exec'),ns);self.Runner=ns['Runner'];self.runner=self.Runner()
        self.runner.store=types.SimpleNamespace(response_bytes=lambda source:b'official raw fixture')
        self.official=types.SimpleNamespace(CanonicalRunner=self.Runner,FORMAL_ADAPTER=actual_formal_binding())
        self.url='https://www.boatrace.jp/owpc/pc/race/odds3t?hd=20261114&jcd=20&rno=6'
        self.morning={'SNAPSHOT':{'PAYLOAD':{'PREDEADLINE_PLAN':[{**task('ODDS3T'),'URL':self.url}]}}}
        receipt={'SCHEMA':'RECEIPT','SOURCE_ID':'odds3t-'+KEY,'HOST':'www.boatrace.jp',
            'URL':self.url,'FINAL_URL':self.url,'STATUS':'HTTP_200_BYTE_EXACT_READBACK','CAPTURED_AT_JST':NOW.isoformat()}
        self.odds={'SNAPSHOT':{'STAGE':'PREDEADLINE','NAME':'odds3t-'+KEY,'SOURCE_RECEIPTS':[receipt],
            'PAYLOAD':{'STATUS':'PREDEADLINE_SOURCE_COMPLETE','RACE_KEY':KEY,'KIND':'ODDS3T',
                'CAPTURED_AT_JST':NOW.isoformat(),'PARSED':{'ODDS_ROWS':copy.deepcopy(self.rows)}}}}

    def market(self):return self.runner._validated_odds_only_market(self.morning,self.odds,KEY)

    def set_time(self,at):
        self.odds['SNAPSHOT']['SOURCE_RECEIPTS'][0]['CAPTURED_AT_JST']=at.isoformat()
        self.odds['SNAPSHOT']['PAYLOAD']['CAPTURED_AT_JST']=at.isoformat()

    def test_ten_minute_receipt_passes_exact_original_raw_market_checks(self):
        before=copy.deepcopy((self.morning,self.odds));original=self.Runner._validated_odds_only_market
        with self.assertRaisesRegex(old.PipelineError,'ODDS_ONLY_CAPTURE_WINDOW'):self.market()
        with window.verified_odds_window(self.official) as admitted:
            self.assertTrue(admitted);self.assertEqual(120,len(self.market()))
        self.assertEqual(before,(self.morning,self.odds))
        self.assertIs(original,self.Runner._validated_odds_only_market)

    def test_earlier_than_ten_minutes_or_at_cutoff_is_rejected(self):
        with window.verified_odds_window(self.official):
            for at in (NOW-timedelta(seconds=1),DEADLINE):
                self.set_time(at)
                with self.assertRaisesRegex(old.PipelineError,'ODDS_ONLY_CAPTURE_WINDOW'):self.market()

    def test_wrong_url_or_changed_raw_values_still_fail(self):
        with window.verified_odds_window(self.official):
            self.odds['SNAPSHOT']['SOURCE_RECEIPTS'][0]['FINAL_URL']=self.url+'&wrong=1'
            with self.assertRaisesRegex(old.PipelineError,'SOURCE_BINDING'):self.market()
            self.odds['SNAPSHOT']['SOURCE_RECEIPTS'][0]['FINAL_URL']=self.url
            self.odds['SNAPSHOT']['PAYLOAD']['PARSED']['ODDS_ROWS'][0]['MARKET_ODDS']=99.0
            with self.assertRaisesRegex(old.PipelineError,'RAW_REPARSE_BINDING'):self.market()

    def test_window_restores_after_error_and_unknown_source_is_not_patched(self):
        original=self.Runner._validated_odds_only_market
        original_plan=self.official.FORMAL_ADAPTER._bind_predeadline_plan
        with self.assertRaisesRegex(RuntimeError,'fixture'):
            with window.verified_odds_window(self.official):raise RuntimeError('fixture')
        self.assertIs(original,self.Runner._validated_odds_only_market)
        self.assertIs(original_plan,self.official.FORMAL_ADAPTER._bind_predeadline_plan)
        with patch.object(window,'ODDS_WINDOW_SHA','0'*64):
            with window.verified_odds_window(self.official) as admitted:self.assertFalse(admitted)
        self.assertIs(original,self.Runner._validated_odds_only_market)
        self.assertIs(original_plan,self.official.FORMAL_ADAPTER._bind_predeadline_plan)
        self.assertFalse(getattr(self.Runner,'_g11_ten_minute_odds_window',False))


class FormalPlanTests(unittest.TestCase):
    def setUp(self):
        self.market=VerifiedMarketTests(methodName='runTest');self.market.setUp()
        self.official=self.market.official;self.invocation=self.official.FORMAL_ADAPTER
        self.bridge={'PREDEADLINE_PLAN':[task(k) for k in ('BEFOREINFO','ODDS3T')],
            'RAW_DAY':{'rows':[[KEY,DEADLINE.strftime('%H:%M')]]*6}}
        self.context={'BEFOREINFO_CAPTURED_AT_JST':NOW.isoformat(),'ODDS_CAPTURED_AT_JST':NOW.isoformat()}
        self.sources={t['KIND']:{'SNAPSHOT':{'NAME':t['SOURCE_ID'],'SOURCE_RECEIPTS':[
            {'SOURCE_ID':t['SOURCE_ID'],'URL':t['URL']}]}} for t in self.bridge['PREDEADLINE_PLAN']}
        clock=patch.object(window,'datetime',wraps=datetime);self.clock=clock.start();self.addCleanup(clock.stop)
        self.clock.now.return_value=DEADLINE-timedelta(seconds=1)

    def bind(self):
        return self.invocation._bind_predeadline_plan(self.bridge,self.context,
            self.sources['BEFOREINFO'],self.sources['ODDS3T'],KEY)

    def test_actual_formal_gate_reproduces_t10_rejection_then_accepts_unchanged_evidence(self):
        before=copy.deepcopy((self.bridge,self.context,self.sources))
        with self.assertRaisesRegex(self.invocation.FormalP3InvocationError,'P07_PREDEADLINE_FRESHNESS_BINDING:BEFOREINFO'):
            self.bind()
        with window.verified_odds_window(self.official) as admitted:
            self.assertTrue(admitted)
            self.assertEqual(self.bridge['PREDEADLINE_PLAN'],self.bind()['TASKS'])
            self.assertEqual(120,len(self.market.market()))
            self.assertTrue(self.official.CanonicalRunner._g11_ten_minute_odds_window)
        self.assertEqual(before,(self.bridge,self.context,self.sources))

    def test_reviewed_inner_replacement_retains_t10_guard_and_uses_new_decoder(self):
        from exhibition_input_compatibility_v1 import _keep_wrappers
        replacement_module=actual_formal_binding()
        replacement=replacement_module._bind_predeadline_plan
        checked=[]
        native_require=replacement_module._require
        def observed_require(condition,reason):
            checked.append(reason)
            return native_require(condition,reason)
        replacement_module._require=observed_require
        with window.verified_odds_window(self.official):
            wrapper=self.invocation._bind_predeadline_plan
            # Populate the old decoder cache before the exhibition adapter
            # replaces the inner function. Its old cached globals cannot win.
            self.bind()
            adapted=_keep_wrappers(wrapper,replacement)
            self.assertIs(adapted.__wrapped__,replacement)
            self.assertIs(adapted.__code__,wrapper.__code__)
            self.invocation._bind_predeadline_plan=adapted
            self.assertEqual(self.bridge['PREDEADLINE_PLAN'],self.bind()['TASKS'])
            self.assertIn('P07_PREDEADLINE_FRESHNESS_BINDING:BEFOREINFO',checked)
            self.context['ODDS_CAPTURED_AT_JST']=(NOW-timedelta(seconds=1)).isoformat()
            with self.assertRaisesRegex(replacement_module.FormalP3InvocationError,'P07_PREDEADLINE_FRESHNESS_BINDING:ODDS3T'):
                self.bind()

    def test_exhibition_packet_keeps_each_resource_inside_its_seven_minute_window(self):
        import inspect
        import sys
        source_sha=hashlib.sha256(inspect.getsource(self.invocation._bind_predeadline_plan).encode()).hexdigest()
        if source_sha not in (window.BOATCAST_FORMAL_PLAN_SHA, window.EXHIBITION_ONLY_FORMAL_PLAN_SHA):
            self.skipTest('historical formal plan has no BOATCAST packet')
        task=self.bridge['PREDEADLINE_PLAN'][0]
        operative_url='https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20261114&jcd=20&rno=6'
        task['URL']=operative_url
        for label in self.context:
            self.context[label]=(DEADLINE-timedelta(minutes=6)).isoformat()
        receipts=[{'HOST':'race.boatcast.jp','CAPTURED_AT_JST':task['DUE_AT_JST'],
                   'SOURCE_ID':f'saved-source-{kind}','URL':f'https://race.boatcast.jp/{kind}'}
                  for kind in ('tkz','stt','sui','str3')]
        self.sources['BEFOREINFO']['SNAPSHOT']={
            'NAME':'published-exhibition-'+KEY,'SOURCE_RECEIPTS':receipts,
            'PAYLOAD':{'STATUS':'INDEPENDENT_BOATCAST_PREVIEW','DEADLINE_JST':DEADLINE.isoformat()}}
        publisher=types.ModuleType('g11.canonical.published_preview_v1')
        publisher.source_matches=lambda *_:False
        provider=types.ModuleType('g11.canonical.boatcast_preview_v1')
        provider.BEFORE='INDEPENDENT_BOATCAST_PREVIEW'
        provider.validate_snapshot=lambda *_:True
        provider.source_matches=lambda *_:True
        canonical=types.ModuleType('g11.canonical')
        canonical.published_preview_v1=publisher;canonical.boatcast_preview_v1=provider
        g11=types.ModuleType('g11');g11.canonical=canonical
        with patch.dict(sys.modules,{'g11':g11,'g11.canonical':canonical,
                'g11.canonical.published_preview_v1':publisher,
                'g11.canonical.boatcast_preview_v1':provider}),window.verified_odds_window(self.official) as admitted:
            self.assertTrue(admitted)
            self.bind()
            receipts[0]['CAPTURED_AT_JST']=(DEADLINE-timedelta(minutes=8)).isoformat()
            with self.assertRaisesRegex(self.invocation.FormalP3InvocationError,'P07_PREDEADLINE_FRESHNESS_BINDING:BEFOREINFO'):
                self.bind()

    def test_exhibition_only_t10_plan_readback_does_not_require_market(self):
        plan_reader = self.invocation._bind_predeadline_plan
        if hashlib.sha256(inspect.getsource(plan_reader).encode()).hexdigest() != window.EXHIBITION_ONLY_FORMAL_PLAN_SHA:
            self.skipTest('historical source predates exhibition-only forecasts')
        key = '20261205-20-06'
        deadline = datetime.fromisoformat('2026-12-05T12:10:00+09:00')
        self.clock.now.return_value = deadline - timedelta(seconds=1)
        tasks = [{**t, 'RACE_KEY': key, 'SOURCE_ID': t['SOURCE_ID'].replace(KEY, key),
                  'DUE_AT_JST': (deadline - timedelta(minutes=7)).isoformat(),
                  'MUST_FINISH_BEFORE_JST': deadline.isoformat()} for t in self.bridge['PREDEADLINE_PLAN']]
        bridge = {'PREDEADLINE_PLAN': tasks, 'RAW_DAY': {'rows': [[key, '12:10']] * 6}}
        before = {'SNAPSHOT': {'NAME': tasks[0]['SOURCE_ID'],
                  'SOURCE_RECEIPTS': [{'SOURCE_ID': tasks[0]['SOURCE_ID'], 'URL': tasks[0]['URL']}]}}
        context = {'BEFOREINFO_CAPTURED_AT_JST': (deadline - timedelta(minutes=10)).isoformat(),
                   'ODDS_CAPTURED_AT_JST': None}
        with window.verified_odds_window(self.official) as admitted:
            self.assertTrue(admitted)
            def bind():
                return self.invocation._bind_predeadline_plan(bridge, context, before, None, key)
            self.assertEqual([tasks[0]], bind()['TASKS'])
            for at in (deadline - timedelta(minutes=10, seconds=1), deadline):
                with self.subTest(at=at), patch.dict(context, BEFOREINFO_CAPTURED_AT_JST=at.isoformat()):
                    with self.assertRaisesRegex(self.invocation.FormalP3InvocationError, 'P07_PREDEADLINE_FRESHNESS_BINDING'):
                        bind()

    def test_each_real_source_accepts_t10_t7_and_last_second_only(self):
        with window.verified_odds_window(self.official):
            for name in self.context:
                for at in (NOW,NOW+timedelta(minutes=3),DEADLINE-timedelta(seconds=1)):
                    self.context[name]=at.isoformat();self.bind()
                self.context[name]=NOW.isoformat()

    def test_both_sources_reject_old_other_day_future_and_cutoff_receipts(self):
        with window.verified_odds_window(self.official):
            for name in self.context:
                for at in (NOW-timedelta(seconds=1),NOW-timedelta(days=1),DEADLINE,DEADLINE+timedelta(seconds=1)):
                    with self.subTest(source=name,at=at):
                        self.context[name]=at.isoformat()
                        with self.assertRaisesRegex(self.invocation.FormalP3InvocationError,'P07_PREDEADLINE_FRESHNESS_BINDING'):
                            self.bind()
                self.context[name]=NOW.isoformat()
            self.clock.now.return_value=NOW
            for name in self.context:
                self.context[name]=(NOW+timedelta(seconds=1)).isoformat()
                with self.assertRaisesRegex(self.invocation.FormalP3InvocationError,'P07_PREDEADLINE_FRESHNESS_BINDING'):
                    self.bind()
                self.context[name]=NOW.isoformat()

    def test_original_seven_minute_plan_source_kind_and_url_checks_stay_active(self):
        with window.verified_odds_window(self.official):
            for field,value in (('SOURCE_ID','beforeinfo-wrong'),('URL','https://www.boatrace.jp/wrong'),
                    ('KIND','ODDS3T'),('DUE_AT_JST',NOW.isoformat())):
                saved=self.bridge['PREDEADLINE_PLAN'][0][field]
                self.bridge['PREDEADLINE_PLAN'][0][field]=value
                with self.assertRaises(self.invocation.FormalP3InvocationError):self.bind()
                self.bridge['PREDEADLINE_PLAN'][0][field]=saved

    def test_unknown_formal_source_keeps_both_gates_and_collector_at_seven_minutes(self):
        market=self.official.CanonicalRunner._validated_odds_only_market
        formal=self.invocation._bind_predeadline_plan
        with patch.multiple(window, FORMAL_PLAN_SHA='0'*64, STADIUM_FORMAL_PLAN_SHA='0'*64,
                ALTERNATE_FORMAL_PLAN_SHA='0'*64, BOATCAST_FORMAL_PLAN_SHA='0'*64,
                EXHIBITION_ONLY_FORMAL_PLAN_SHA='0'*64):
            with window.verified_odds_window(self.official) as admitted:
                self.assertFalse(admitted)
                self.assertIs(market,self.official.CanonicalRunner._validated_odds_only_market)
                self.assertIs(formal,self.invocation._bind_predeadline_plan)
                self.assertFalse(getattr(self.official.CanonicalRunner,'_g11_ten_minute_odds_window',False))
                with self.assertRaises(self.invocation.FormalP3InvocationError):self.bind()
                with self.assertRaisesRegex(old.PipelineError,'ODDS_ONLY_CAPTURE_WINDOW'):self.market.market()


class AvailabilityReceiptTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('critical_saved_publication_v1.official_input_compatibility',return_value=nullcontext()))
        self.market=VerifiedMarketTests(methodName='runTest');self.market.setUp()
        self.official=self.market.official
        root=Path(os.environ.get('G11_RETRY_SOURCE_ROOT',Path(__file__).resolve().parents[1]/'.g11-private'))
        path=root/'g11/canonical/predeadline_availability_v1.py'
        if not path.is_file():self.skipTest('legacy frozen source predates official availability receipts')
        self.helper=types.ModuleType('actual_availability_receipt')
        exec(compile(path.read_text(),str(path),'exec'),self.helper.__dict__)
        self.helper._pipeline=lambda:types.SimpleNamespace(_require=old.require,_parse_jst=datetime.fromisoformat)
        self.official.PREDEADLINE_AVAILABILITY=self.helper
        self.task={**task('ODDS3T'),'URL':self.market.url}
        self.receipt={**self.market.odds['SNAPSHOT']['SOURCE_RECEIPTS'][0],'SHA256':'a'*64}
        self.withdrawal={'WITHDRAWN_BOATS':[3],'ACTIVE_BOATS':[1,2,4,5,6]}

    def payload(self):return self.helper._payload(self.task,self.receipt,self.withdrawal)

    def test_actual_t10_withdrawal_receipt_no_longer_stops_the_collector(self):
        before=copy.deepcopy((self.task,self.receipt,self.withdrawal));original=self.helper._payload
        with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):self.payload()
        with window.verified_odds_window(self.official) as admitted:
            self.assertTrue(admitted)
            result=self.payload()
            self.assertEqual(NOW.isoformat(),result['CAPTURED_AT_JST'])
            self.assertEqual([3],result['WITHDRAWN_BOATS'])
            self.assertFalse(result['MODEL_INFERENCE_PERFORMED'])
        self.assertIs(original,self.helper._payload)
        self.assertEqual(before,(self.task,self.receipt,self.withdrawal))

    def test_early_cutoff_future_and_unbound_receipts_remain_rejected(self):
        with window.verified_odds_window(self.official):
            for at in (NOW-timedelta(seconds=1),DEADLINE,NOW-timedelta(days=1)):
                self.receipt['CAPTURED_AT_JST']=at.isoformat()
                with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):self.payload()
            self.receipt['CAPTURED_AT_JST']=NOW.isoformat()
            for key,value in (('SOURCE_ID','odds3t-wrong'),('URL',self.market.url+'&wrong=1'),
                    ('FINAL_URL','https://example.invalid/'),('SHA256','not-a-sha')):
                original=self.receipt[key];self.receipt[key]=value
                with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):self.payload()
                self.receipt[key]=original
            with patch.object(window,'datetime',wraps=datetime) as clock:
                clock.now.return_value=NOW
                self.receipt['CAPTURED_AT_JST']=(NOW+timedelta(seconds=1)).isoformat()
                with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):self.payload()

    def test_unknown_availability_source_keeps_all_three_original_gates(self):
        original=self.helper._payload
        market=self.official.CanonicalRunner._validated_odds_only_market
        formal=self.official.FORMAL_ADAPTER._bind_predeadline_plan
        with patch.object(window,'AVAILABILITY_WINDOW_SHA','0'*64):
            with window.verified_odds_window(self.official) as admitted:
                self.assertFalse(admitted)
                self.assertIs(original,self.helper._payload)
                self.assertIs(market,self.official.CanonicalRunner._validated_odds_only_market)
                self.assertIs(formal,self.official.FORMAL_ADAPTER._bind_predeadline_plan)
                self.assertFalse(getattr(self.official.CanonicalRunner,'_g11_ten_minute_odds_window',False))
                with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):self.payload()

    def test_saved_t10_withdrawal_reopens_during_night_without_rewriting_evidence(self):
        import tempfile
        raw=b'synthetic official withdrawal response'
        self.receipt['SHA256']=hashlib.sha256(raw).hexdigest()
        morning={'SNAPSHOT':{'PAYLOAD':{'PREDEADLINE_PLAN':[self.task]}}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);writes=[]
            def load(stage,name):
                if stage=='morning':return morning
                data=(root/'snapshots'/stage/(name+'.json')).read_bytes()
                return {'SNAPSHOT':json.loads(data),'SNAPSHOT_SHA256':hashlib.sha256(data).hexdigest()}
            def commit(stage,name,payload,receipts):
                path=root/'snapshots'/stage/(name+'.json');path.parent.mkdir(parents=True,exist_ok=True)
                with path.open('x') as output:
                    json.dump({'STAGE':'PREDEADLINE','NAME':name,'PAYLOAD':payload,'SOURCE_RECEIPTS':receipts},output)
                writes.append(path)
            store=types.SimpleNamespace(root=root,response_bytes=lambda sid:raw,
                commit_snapshot=commit,load_verified_snapshot=load)
            with patch.object(self.helper,'parse_official_withdrawal',return_value=self.withdrawal), \
                    patch.object(window,'datetime',wraps=datetime) as clock:
                clock.now.return_value=NOW+timedelta(seconds=1)
                with window.verified_odds_window(self.official):
                    saved=self.helper.save(store,self.task,self.receipt,self.withdrawal,NOW+timedelta(seconds=1))
                original_bytes=writes[0].read_bytes()
                clock.now.return_value=DEADLINE+timedelta(hours=1)
                with window.verified_odds_window(self.official):
                    self.assertEqual(saved,self.helper.load_verified(store,KEY))
                self.assertEqual(original_bytes,writes[0].read_bytes())
                self.assertEqual(1,len(writes))


    def test_saved_publication_reopens_t10_availability_without_regenerating_or_rewriting(self):
        import tempfile
        from unittest.mock import Mock
        import critical_saved_publication_v1 as early
        raw=b'synthetic retained official withdrawal bytes'
        self.receipt['SHA256']=hashlib.sha256(raw).hexdigest()
        morning={'SNAPSHOT':{'PAYLOAD':{'PREDEADLINE_PLAN':[self.task]}}}
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);root=state/'store';writes=[]
            def load(stage,name):
                if stage=='morning':return morning
                data=(root/'snapshots'/stage/(name+'.json')).read_bytes()
                return {'SNAPSHOT':json.loads(data),'SNAPSHOT_SHA256':hashlib.sha256(data).hexdigest()}
            def commit(stage,name,payload,receipts):
                path=root/'snapshots'/stage/(name+'.json');path.parent.mkdir(parents=True,exist_ok=True)
                with path.open('x') as output:
                    json.dump({'STAGE':'PREDEADLINE','NAME':name,'PAYLOAD':payload,'SOURCE_RECEIPTS':receipts},output)
                writes.append(path)
            store=types.SimpleNamespace(root=root,response_bytes=lambda sid:raw,
                commit_snapshot=commit,load_verified_snapshot=load)
            authority={'authority_sha256':'a'*64,'runtime_source_sha':'b'*40}
            (state/'relay-state.json').write_text(json.dumps({'OPERATIONAL_DATE_JST':DAY,'CRITICAL':{
                'OPERATIONAL_DATE':DAY,'CRITICAL_CHECKPOINT_STATUS':'PASS','LAST_CRITICAL_RUN_ID':'123',
                'AUTHORITY_SHA256':'a'*64,'RUNTIME_SOURCE_SHA':'b'*40,
                'LAST_TIMELY_P3_LIVE_COUNT':1,'LAST_TIMELY_V53_COUNT':1}}))
            runtime=types.SimpleNamespace(verify_runtime=Mock(return_value=authority),verify_locks=Mock(),
                feed_binding=Mock(return_value=authority))
            publisher=types.SimpleNamespace(load_locked_publication=Mock(return_value={'READ_ONLY':True}))
            saved_live={'practical_bets':['1-2-3'],'captured_at_jst':NOW.isoformat(),'snapshot_sha256':'c'*64}
            def build(*args,**kwargs):
                availability=self.helper.public_by_race(store,[KEY])
                return {'stage':'PREDEADLINE','status':'PASS','operational_date_jst':DAY,
                    'races':[{'key':KEY,'predeadline':saved_live,'predeadline_availability':availability[KEY]}]}
            relay=types.SimpleNamespace(_morning_projection=Mock(return_value={}),build_feed=Mock(side_effect=build),
                predeadline_availability=types.SimpleNamespace(_pipeline=lambda:self.official))
            with patch.object(self.helper,'parse_official_withdrawal',return_value=self.withdrawal), \
                    patch.object(window,'datetime',wraps=datetime) as clock:
                clock.now.return_value=NOW+timedelta(seconds=1)
                with window.verified_odds_window(self.official):
                    self.helper.save(store,self.task,self.receipt,self.withdrawal,NOW+timedelta(seconds=1))
                original_bytes=writes[0].read_bytes();original_gate=self.helper._payload
                with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_OFFICIAL_RECEIPT_BINDING'):
                    self.helper.public_by_race(store,[KEY])
                clock.now.return_value=DEADLINE+timedelta(hours=1)
                with patch.object(store,'commit_snapshot',side_effect=AssertionError('publication is read only')):
                    for attempt in range(2):
                        self.assertTrue(early.project_saved(state,DAY,'123',state/'frozen',state/'feed.json',
                            authority_module=runtime,relay=relay,publisher=publisher,now=clock.now.return_value))
                        feed=json.loads((state/'feed.json').read_text())
                        self.assertEqual(saved_live,feed['races'][0]['predeadline'])
                        self.assertEqual([3],feed['races'][0]['predeadline_availability']['withdrawn_boats'])
                self.assertEqual(original_bytes,writes[0].read_bytes());self.assertEqual(1,len(writes))
                self.assertIs(original_gate,self.helper._payload)
                with patch.object(self.helper,'parse_official_withdrawal',return_value=None):
                    with self.assertRaisesRegex(old.PipelineError,'AVAILABILITY_WITHDRAWAL_EVIDENCE_MISSING'):
                        early.project_saved(state,DAY,'123',state/'frozen',state/'feed.json',
                            authority_module=runtime,relay=relay,publisher=publisher,now=clock.now.return_value)
                self.assertIs(original_gate,self.helper._payload)


class HotAvailabilityReceiptWindowTests(unittest.TestCase):
    def test_saved_receipts_use_the_approved_date_scoped_window_without_rewriting_locks(self):
        import hot_delta_transport_v1 as transport
        for day, minutes in [('2026-11-13', 7), ('2026-11-14', 10), ('2026-11-16', 10)]:
            deadline = datetime.fromisoformat(day+'T12:31:00+09:00')
            key = day.replace('-', '')+'-18-09'
            saved = {'snapshot_sha256': 'a'*64, 'practical_bets': ['1-2-3']}
            row = {'key': key, 'date_jst': day, 'venue_code': '18', 'race': 9,
                'deadline_jst': deadline.isoformat(), 'predeadline': saved,
                'predeadline_availability': {
                    'schema': 'G11_PREDEADLINE_AVAILABILITY_V1', 'status': 'UNAVAILABLE',
                    'reason': 'OFFICIAL_WITHDRAWAL_UNSUPPORTED_FIELD_SIZE',
                    'withdrawn_boats': [3], 'active_boats': [1, 2, 4, 5, 6],
                    'captured_at_jst': '', 'source_snapshot_sha256': 'b'*64,
                    'official_response_sha256': 'c'*64,
                    'source_url': 'https://www.boatrace.jp/owpc/pc/race/odds3t?rno=9&jcd=18&hd='+day.replace('-', '')}}
            receipt = row['predeadline_availability']
            for seconds in [minutes*60, minutes*60-1, 1]:
                receipt['captured_at_jst'] = (deadline-timedelta(seconds=seconds)).isoformat()
                before = copy.deepcopy(row)
                self.assertEqual(receipt, transport.validate_availability(row, day))
                self.assertEqual(before, row)
                self.assertIs(saved, row['predeadline'])
            for seconds in [minutes*60+1, 0, -1]:
                receipt['captured_at_jst'] = (deadline-timedelta(seconds=seconds)).isoformat()
                with self.assertRaisesRegex(RuntimeError, 'HOT_AVAILABILITY_CAPTURE'):
                    transport.validate_availability(row, day)
            receipt['captured_at_jst'] = (deadline-timedelta(minutes=minutes)).isoformat()
            for field, value, error in [
                    ('official_response_sha256', '', 'HASH'),
                    ('active_boats', [1, 2, 3, 4, 5], 'ROSTER'),
                    ('source_url', receipt['source_url'].replace('rno=9', 'rno=8'), 'SOURCE'),
                    ('captured_at_jst', receipt['captured_at_jst'].replace(day, '2026-11-12'), 'CAPTURE')]:
                invalid = copy.deepcopy(row)
                invalid['predeadline_availability'][field] = value
                with self.assertRaisesRegex(RuntimeError, 'HOT_AVAILABILITY_'+error):
                    transport.validate_availability(invalid, day)


class VerifiedStadiumHandoffTests(unittest.TestCase):
    def test_only_new_unexpired_bound_originals_signal_handoff(self):
        import hashlib
        from datetime import datetime, timedelta
        from pathlib import Path
        from types import SimpleNamespace
        from tempfile import TemporaryDirectory
        import critical_formal_lock_scope_v1 as scope

        key = '20261120-24-04'
        day = '2026-11-20'
        name = 'venue-market-' + key
        limit = datetime.fromisoformat(day + 'T16:43:00+09:00')
        now = limit - timedelta(minutes=3)
        url = 'https://www.omurakyotei.jp/yosou/sp/odds/?day=20261120&race=04'
        raw = b'saved-original'
        sha = hashlib.sha256(raw).hexdigest()
        receipt = dict(SOURCE_ID='odds3t-omura-'+key+'-'+sha, URL=url, FINAL_URL=url,
            SHA256=sha, HOST='www.omurakyotei.jp', STATUS='HTTP_200_BYTE_EXACT_READBACK',
            CAPTURED_AT_JST=now.isoformat())
        snap = {'SOURCE_RECEIPTS':[receipt], 'PAYLOAD':dict(RACE_KEY=key, KIND='ODDS3T',
            STATUS='OMURA_OFFICIAL_PUBLISHED_MARKET', PUBLISHER=receipt['HOST'],
            CAPTURED_AT_JST=now.isoformat(), PARSED={'ODDS_ROWS':list(range(120))})}
        plan = [dict(RACE_KEY=key, KIND='ODDS3T', MUST_FINISH_BEFORE_JST=limit.isoformat())]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/'snapshots/predeadline'/(name+'.json')
            path.parent.mkdir(parents=True)
            path.touch()
            store = SimpleNamespace(root=root, response_bytes=lambda sid: raw,
                                    load_verified_snapshot=lambda stage,n: {'SNAPSHOT':snap})
            self.assertEqual(scope.timely_stadium_sources(store,day,plan,set(),now), [name])
            self.assertEqual(scope.timely_stadium_sources(store,day,plan,{name},now), [])
            self.assertEqual(scope.timely_stadium_sources(store,day,plan,set(),limit), [])
            store.response_bytes = lambda sid: b'changed'
            self.assertEqual(scope.timely_stadium_sources(store,day,plan,set(),now), [])


if __name__=='__main__':unittest.main()

