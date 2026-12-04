"""Scope evidence and bounded market-to-exhibition handoff contracts."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import ast
import importlib
import inspect
import textwrap
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import independent_fallback_v1 as adapter

JST = timezone(timedelta(hours=9))
DAY = '2026-11-27'
KEY = '20261127-24-02'


def fixture():
    now = datetime(2026,11,27,23,54,tzinfo=JST)
    url = 'https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20261127&jcd=24&rno=2'
    task = {'SOURCE_ID':'beforeinfo-'+KEY,'KIND':'BEFOREINFO','RACE_KEY':KEY,'URL':url,
            'MUST_FINISH_BEFORE_JST':(now+timedelta(minutes=5)).isoformat()}
    events = []
    for rid, stamp, outcome, status, sid in [('recovered','12:00','HTTP_200',200,'odds3t-'+KEY),
                                            ('stopped','12:01','HTTP_403',403,task['SOURCE_ID'])]:
        at = DAY+'T'+stamp+':00+09:00'
        events += [{'TYPE':'REQUEST_STARTED','AT_JST':at,'PAYLOAD':{'REQUEST_ID':rid,'SOURCE_ID':sid,
                    'HOST':adapter.NATIONAL,'URL_SHA256':sha256(url.encode()).hexdigest()}},
                   {'TYPE':'OUTCOME_RECORDED','AT_JST':at,'PAYLOAD':{'REQUEST_ID':rid,
                    'OUTCOME':outcome,'HTTP_STATUS':status}}]
    state = {'REQUEST_POLICY':'G11_LIVE_REFUSAL_RECOVERY_V1','STOPPED':True,'ACTIVE_REQUEST':None,
             'STOPPED_AT_JST':DAY+'T12:01:00+09:00','REFUSAL_RECOVERY':{'ATTEMPT_COUNT':1,
             'STATUS':'EXHAUSTED','REQUEST_ID':'recovered'}}
    morning = {'OPERATIONAL_DATE_JST':DAY,'PREDEADLINE_PLAN':[task]}
    store = NS(ledger=NS(state=lambda:deepcopy(state),events=lambda:deepcopy(events)),
               load_verified_snapshot=lambda *_:{'SNAPSHOT':{'PAYLOAD':morning}})
    return store,state,events,morning,now


class IdleFallbackTests(unittest.TestCase):
    def run_case(self, *, closer=False, captured=False, changed=False, late=False):
        day, key = '2026-12-03', '20261203-17-02'
        t = datetime.fromisoformat(day+'T10:32:28+09:00')
        due, release = t + timedelta(seconds=32), t + timedelta(hours=2)
        sid = 'beforeinfo-'+key
        events = [{'TYPE':'REQUEST_STARTED','AT_JST':t.isoformat(),
                   'PAYLOAD':{'REQUEST_ID':'a','SOURCE_ID':sid,'HOST':adapter.NATIONAL}},
                  {'TYPE':'OUTCOME_RECORDED','AT_JST':t.isoformat(),'PAYLOAD':{
                      'REQUEST_ID':'a','HTTP_STATUS':403,'OUTCOME':'HTTP_403'}}]
        state = {'STOPPED':False,'ACTIVE_REQUEST':None,'REQUEST_POLICY':'G11_LIVE_REFUSAL_RECOVERY_V1',
                 'PAUSE_UNTIL':{adapter.NATIONAL:release},
                 'PAUSE_STARTED_AT_JST':{adapter.NATIONAL:t.isoformat()}}
        task = {'KIND':'BEFOREINFO','SOURCE_ID':sid,'RACE_KEY':key,'DUE_AT_JST':due.isoformat(),
                'MUST_FINISH_BEFORE_JST':(due+timedelta(minutes=7)).isoformat()}
        plan = [task]
        if closer:
            other = '20261203-21-05'
            plan.append(dict(task, RACE_KEY=other, SOURCE_ID='beforeinfo-'+other,
                             DUE_AT_JST=(due-timedelta(minutes=6)).isoformat(),
                             MUST_FINISH_BEFORE_JST=(due+timedelta(minutes=1)).isoformat()))
        morning = {'SNAPSHOT_SHA256':'b'*64, 'SNAPSHOT':{'PAYLOAD':{
            'OPERATIONAL_DATE_JST':day,'PREDEADLINE_PLAN':plan}}}
        prior = {'LIVE_SOURCE_FAILOVER':{'STATUS':'NO_FAILED_OPEN_INPUTS','FAILED_INPUTS':[],
                 'SKIPPED':[],'ELIGIBLE_ODDS3T':[],'ELIGIBLE_BEFOREINFO':[],'MARKET_ATTEMPT_LIMIT':1}}
        with TemporaryDirectory() as folder:
            owner = Path(folder)/'daily-runtime'/day/'authority.json'
            owner.parent.mkdir(parents=True)
            owner.write_text(json.dumps({'immutable':True,'operational_date_jst':day,'authority_sha256':'a'*64}))
            store = NS(root=Path(folder)/'store',ledger=NS(state=lambda:state, events=lambda:events),
                       load_verified_snapshot=lambda *_:morning)
            now, waits, calls = [t], [], []
            def sleep(seconds):
                waits.append(seconds)
                now[0] += timedelta(seconds=seconds + (100 if late else 0))
                if changed:
                    state['STOPPED'] = True
            runner = NS(store=store, client=NS(clock=lambda:now[0]), sleeper=sleep,
                        _formal_prediction_scope=lambda *a,**kw:(None,[r['RACE_KEY'] for r in plan],None))
            def original(runner, acquisition):
                calls.append(now[0])
                return {'selected':'T-7'}
            digest = sha256(textwrap.dedent(inspect.getsource(original)).encode()).hexdigest()
            with patch.dict(adapter.FUNCTIONS, {'live_source_failover_v1':('capture',digest,1)}):
                result = adapter.wait_for_idle_fallback(runner, day, {'ACQUIRED':[sid] if captured else []},original,prior)
            return waits, calls, result is prior

    def test_one_open_slot_after_103228_without_primary_request(self):
        waits,calls,prior = self.run_case()
        self.assertEqual(waits,[32])
        self.assertEqual(calls,[datetime.fromisoformat('2026-12-03T10:33:00+09:00')])
        self.assertFalse(prior)

    def test_prior_open_race_new_inputs_or_changed_wake_never_admit(self):
        for param in ('closer','captured','changed','late'):
            with self.subTest(param=param):
                waits,calls,prior = self.run_case(**{param:True})
                self.assertEqual(waits,[] if param in ('closer','captured') else [32])
                self.assertEqual(calls,[])
                self.assertTrue(prior)


class OverlapProofTests(unittest.TestCase):
    def setUp(self):
        self.t = TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        day, key = DAY, KEY
        self.local_time = DAY+'T10:00:00+09:00'
        self.end = datetime.fromisoformat(DAY+'T10:05:00+09:00')
        self.owner = {'schema':'G11_DAILY_RUNTIME_AUTHORITY_V1','immutable':True,'operational_date_jst':day,'authority_sha256':'f'*64,'runtime_source_sha':'1'*40,
                      'p3':{'version':'fixture'}, 'true_ai':{'version':'fixture'}, 'abeken_v53':{'logic_version':'fixture-v53'}, 'wild':{'runtime_version':'fixture'}}
        self.owner.pop('authority_sha256')
        self.owner['authority_sha256'] = sha256(json.dumps(self.owner, sort_keys=True, separators=(',',':')).encode()).hexdigest()
        # Distinct synthetic receipts for all five saved objects.
        names = ['current-growth-p3-live-', 'abeken-v53-shadow-live-', 'beforeinfo-', 'odds3t-', 'predeadline-prediction-']
        self.hashes = [sha256(n.encode()).hexdigest() for n in names]
        p3 = {'STATUS':'CURRENT_GROWTH_P3_LIVE_FORMAL_OUTPUT','RACE_ID':key,'SNAPSHOT':'LIVE','MORNING_LOCK_MUTATED':False,
              'INPUT_PREDEADLINE_SNAPSHOT_SHA256':self.hashes[4],'PRODUCTION_BETS':['4-3-1','2-6-1'],'PRODUCTION_POINTS':2,
              'DATA_CAPTURED_AT':self.local_time,'TRIFECTA_CONFIDENCE':{'PREDICTION_LOCKED_AT':self.local_time}}
        v53 = {'RACE_KEY':key,'FORMAL_USE':True,'BEFOREINFO_SNAPSHOT_SHA256':self.hashes[2],
               'RESULT':{'STATUS':'READY','RACE_ID':key,'SNAPSHOT_TYPE':'PRE_RACE','LEGACY_45_FALLBACK':False,
                         'DECISION':{'BUY_SET':['2-3-1'],'BUY_COUNT':1},'LOCKED_AT':self.local_time,'RUNTIME_LOGIC_VERSION':'fixture-v53'}}
        bodies = [p3, v53, {}, {'PARSED':{'ODDS_ROWS':list(range(120))}},
                  {'BEFOREINFO_SNAPSHOT_SHA256':self.hashes[2], 'ODDS_SNAPSHOT_SHA256':self.hashes[3]}]
        self.snapshots = {n+key:{'SNAPSHOT_SHA256':h,'SNAPSHOT':{'STAGE':'PREDEADLINE','NAME':n+key,'PAYLOAD':b}}
                          for n,h,b in zip(names,self.hashes,bodies)}
        self.store = NS(root=Path(self.t.name)/'store',load_verified_snapshot=lambda stage,n:self.snapshots[n])
        self.active = {'model_sha256':'a'*64,'identity':'b'*64,'calibration_sha256':'c'*64}
        self.gori = {'race_key':key, 'machine_identity':'WILD4','status':'VIRTUAL_PREDEADLINE_LOCK','classification':'FORMAL',
                     'lock_sha256':'6'*64,'odds_snapshot_sha256':self.hashes[3],'upstream_packet_sha256':'9'*64,
                     'model_sha256':'a'*64,'effective_model_identity':'b'*64,'calibration_sha256':'c'*64,
                     'locked_at':self.local_time,'deadline_at':self.end.isoformat(),'bets':[],'bet_count':0,'abstain':True}
        self.p3view = {'status':'READY','snapshot_sha256':self.hashes[0],'captured_at_jst':self.local_time,
                      'practical_bets':p3['PRODUCTION_BETS'][:],'production_points':2,
                      'trifecta_confidence':{'race_id':key,'prediction_locked_at':self.local_time}}
        self.vview = {'formal_use':True,'legacy_45_fallback':False,'runtime_logic_version':'fixture-v53',
                      'live':{'snapshot_sha256':self.hashes[1],'locked_at_jst':self.local_time,'buy_count':1,'practical_bets':['2-3-1']}}
        self.feed = {'generated_at_jst':self.local_time,'source':{'github_sha':'1'*40},'status':'PASS','stage':'PREDEADLINE','operational_date_jst':day,
                     'daily_runtime':dict(self.owner,phase='PREDEADLINE'),
                     'goripan':{'status':'VERIFIED_CANONICAL_PROJECTION','machine_identity':'WILD4','formal_from':'2026-10-08',
                                'observation':{'date':day,'machine_identity':'WILD4','model_sha256':'a'*64,'lifecycle':{'date':day,'active':self.active}}},
                     'races':[{'key':key,'date_jst':day,'formal_status':'FORMAL','deadline_jst':self.end.isoformat(),
                               'predeadline':self.p3view, 'abeken_shadow':{'v53':self.vview}, 'wild_pack':{'wild4':{'goripan':self.gori}}}]}
        self.headers = {'x-g11-source-feed-sha256':'3'*64,'x-g11-wild4-projection-sha256':'4'*64,
                        'x-g11-readback-scope':'WILD4_SAVED_PROJECTION','x-g11-goripan-status':'VERIFIED_CANONICAL_PROJECTION',
                        'x-g11-authority-readback-source':'UPSTREAM','x-g11-daily-authority-sha256':self.owner['authority_sha256']}
        self.receipt = self.store.root.parent/'daily-runtime'/day/'delivery/PREDEADLINE'/('3'*64+'.json')
        self.receipt.parent.mkdir(parents=True)
        doc = {'schema':'G11_DAILY_SITE_DELIVERY_RECEIPT_V1','phase':'PREDEADLINE','operational_date_jst':day,
               'http_success':True,'site_get_readback':'PASS','site_get_sha256':'3'*64,'site_payload_sha256':'3'*64,
               'authority_sha256':self.owner['authority_sha256'],'runtime_source_sha':self.owner['runtime_source_sha']}
        doc['receipt_sha256'] = sha256(json.dumps(doc,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        self.receipt.write_text(json.dumps(doc))

    def verify(self, *, corrupt_body=False):
        from completed_overlap_readback_v1 import delivered, saved_inputs
        raw = json.dumps(self.feed).encode()
        headers = {**self.headers, 'x-g11-feed-sha256':('0'*64 if corrupt_body else sha256(raw).hexdigest())}
        return delivered(self.store, DAY, self.owner, {KEY:(self.end,saved_inputs(self.store,KEY))},headers,raw,self.end-timedelta(seconds=60))

    def test_distinct_three_locks_include_formal_abstain(self):
        self.assertIsNone(self.verify())

    def test_mixed_timing_uses_one_site_read_and_preserves_undelivered_work(self):
        start = datetime.fromisoformat(DAY+'T10:01:28+09:00')
        due = start+timedelta(seconds=32)
        future = DAY.replace('-','')+'-23-03'
        def task(key, end):
            return {'RACE_KEY':key,'SOURCE_ID':'beforeinfo-'+key,'KIND':'BEFOREINFO',
                    'DUE_AT_JST':(end-timedelta(minutes=7)).isoformat(),'MUST_FINISH_BEFORE_JST':end.isoformat()}
        plan = [task(KEY, self.end),task(future,due+timedelta(minutes=7))]
        self.snapshots['official-day-input'] = {'SNAPSHOT_SHA256':'b'*64,'SNAPSHOT':{'PAYLOAD':{
            'OPERATIONAL_DATE_JST':DAY,'PREDEADLINE_PLAN':plan}}}
        events = [{'TYPE':'REQUEST_STARTED','AT_JST':start.isoformat(),'PAYLOAD':{
            'REQUEST_ID':'a','SOURCE_ID':'beforeinfo-'+future,'HOST':adapter.NATIONAL}},
            {'TYPE':'OUTCOME_RECORDED','AT_JST':start.isoformat(),'PAYLOAD':{
            'REQUEST_ID':'a','HTTP_STATUS':403,'OUTCOME':'HTTP_403'}}]
        state = {'STOPPED':False,'ACTIVE_REQUEST':None,'REQUEST_POLICY':'G11_LIVE_REFUSAL_RECOVERY_V1',
                 'PAUSE_UNTIL':{adapter.NATIONAL:start+timedelta(hours=2)},
                 'PAUSE_STARTED_AT_JST':{adapter.NATIONAL:start.isoformat()}}
        self.store.ledger = NS(state=lambda:state,events=lambda:events)
        (self.receipt.parents[2]/'authority.json').write_text(json.dumps(self.owner))
        prior = {'LIVE_SOURCE_FAILOVER':{'STATUS':'NO_FAILED_OPEN_INPUTS','FAILED_INPUTS':[],'SKIPPED':[],
                 'ELIGIBLE_ODDS3T':[],'ELIGIBLE_BEFOREINFO':[],'MARKET_ATTEMPT_LIMIT':1}}
        for mode in ('complete','future','missing_wild','missing_local','timeout','wake_mutation'):
            with self.subTest(mode=mode):
                now, reads, waits, calls = [start], [], [], []
                def fetch(day):
                    reads.append(day)
                    if mode=='timeout':
                        raise TimeoutError
                    feed = deepcopy(self.feed)
                    if mode=='missing_wild':
                        del feed['races'][0]['wild_pack']
                    # All proof checks completed just after T-7; no further wait.
                    if mode=='future':
                        now[0] = due + timedelta(seconds=1)
                    raw = json.dumps(feed).encode()
                    return {**self.headers,'x-g11-feed-sha256':sha256(raw).hexdigest()},raw
                def sleep(seconds):
                    now[0] += timedelta(seconds=seconds)
                    waits.append(seconds)
                    if mode=='wake_mutation':
                        state['STOPPED']=True
                def original(runner, acquisition):
                    calls.append(now[0])
                    return {'late_alternate':True}
                digest = sha256(textwrap.dedent(inspect.getsource(original)).encode()).hexdigest()
                runner=NS(store=self.store,client=NS(clock=lambda:now[0]),sleeper=sleep,
                          _formal_prediction_scope=lambda *a,**k:(None,[KEY,future],None))
                snapshot='odds3t-'+KEY
                held=self.snapshots.pop(snapshot) if mode=='missing_local' else None
                try:
                    with patch.dict(adapter.FUNCTIONS, {'live_source_failover_v1':('capture',digest,1)}), \
                            patch('completed_overlap_readback_v1.fetch_once',side_effect=fetch):
                        r=adapter.wait_for_idle_fallback(runner,DAY,{'ACQUIRED':[]},original,prior)
                finally:
                    state['STOPPED']=False
                    if held:
                        self.snapshots[snapshot]=held
                self.assertEqual(reads,[] if mode=='missing_local' else [DAY])
                self.assertEqual(waits,[32] if mode in ('complete','wake_mutation') else [])
                self.assertEqual(calls,[due] if mode=='complete' else [due+timedelta(seconds=1)] if mode=='future' else [])
                self.assertEqual(r is prior,mode not in ('complete','future'))

    def test_missing_changed_and_unverified_never_clear_overlap(self):
        cases = [(self.gori,{'abstain':False}), (self.feed,{'generated_at_jst':self.end.isoformat()}),
                 (self.gori,{'locked_at':(self.end-timedelta(seconds=5)).isoformat()}), (self.gori,{'bets':['1-1-2'],'bet_count':1,'abstain':False}),
                 (self.gori,{'locked_at':self.end.isoformat()}), (self.gori,{'effective_model_identity':'d'*64}),
                 (self.gori,{'odds_snapshot_sha256':'e'*64}),(self.gori,{'race_key':'20261127-24-09'}),
                 (self.p3view,{'practical_bets':self.p3view['practical_bets'][::-1]}),
                 (self.vview,{'formal_use':False}), (self.vview['live'],{'snapshot_sha256':'c'*64}),
                 (self.headers,{'x-g11-readback-scope':'OTHER'}),(self.headers,{'x-g11-source-feed-sha256':'0'*64}),
                 (self.feed,{'races':self.feed['races']*2}), (self.feed,{'SNAPSHOT_CLASS':'RESCUE'})]
        for obj,diff in cases:
            with self.subTest(fields=tuple(diff)), patch.dict(obj,diff), self.assertRaises(ValueError):
                self.verify()
        with self.assertRaises(ValueError):
            self.verify(corrupt_body=True)
        self.receipt.write_text('{}')
        with self.assertRaises((KeyError,ValueError)):
            self.verify()


class HoldEvidenceTests(unittest.TestCase):
    def test_local_receipt_and_current_host_hold_are_required_for_success_spacing(self):
        now = datetime.fromisoformat(DAY + 'T10:00:15+09:00')
        start = now - timedelta(seconds=15)
        end = start + timedelta(seconds=90)
        digest = 'a' * 64
        source = 'odds3t-boatcast-' + KEY + '-' + digest
        receipt = {'HOST': adapter.BOATCAST, 'SOURCE_ID': source,
                   'SHA256': digest, 'STATUS': 'HTTP_200_BYTE_EXACT_READBACK',
                   'CAPTURED_AT_JST': start.isoformat()}
        with TemporaryDirectory() as folder:
            store = NS(root=Path(folder), response_receipt=lambda sid: receipt)
            path = store.root/'g11/published-preview-state'/adapter.BOATCAST/'host.json'
            path.parent.mkdir(parents=True)
            state = {'host': adapter.BOATCAST, 'source': source, 'race': KEY,
                     'started': start.isoformat(), 'finished': start.isoformat(), 'next': end.isoformat()}
            def observed(status):
                path.write_text(json.dumps(dict(state, status=status)))
                return adapter.market_hold_observation(store, adapter.BOATCAST, now)
            self.assertEqual(observed(200), {'host_hold_until_jst': end.isoformat(),
                                              'reason':'VERIFIED_200_SPACING'})
            state.update(started=(start+timedelta(microseconds=8)).isoformat(),
                         finished=(start+timedelta(seconds=1)).isoformat())
            receipt['CAPTURED_AT_JST'] = state['finished']
            self.assertEqual(observed(200)['reason'], 'VERIFIED_200_SPACING')
            receipt['SHA256'] = 'b' * 64
            self.assertEqual(observed(200)['reason'], 'UNKNOWN_HOLD')
            self.assertEqual(observed(403)['reason'], 'RECORDED_HTTP_403')
            self.assertEqual(observed(429)['reason'], 'RECORDED_HTTP_429')
            state['next'] = now.isoformat()
            with self.assertRaisesRegex(ValueError, 'HOLD_WINDOW'):
                observed(200)


class MarketRecheckTests(unittest.TestCase):
    def simulate(self, *, code=None, held_seconds=89, remaining=86, changed=False,
                 other=False, acquired=False, preview=False, attempted=False, late=False):
        with TemporaryDirectory() as folder:
            start = datetime.fromisoformat(DAY+'T17:59:04+09:00')
            release = start + timedelta(seconds=90)
            current = [release - timedelta(seconds=held_seconds)]
            end = release + timedelta(seconds=remaining)
            path = Path(folder)/'g11/published-preview-state'/adapter.BOATCAST/'host.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'host':adapter.BOATCAST, 'started':start.isoformat(),
                                        'next':release.isoformat(), 'status':code}))
            key = '20261127-12-07'
            tasks = [{'KIND':'ODDS3T','RACE_KEY':key,'SOURCE_ID':'odds3t-'+key,
                      'MUST_FINISH_BEFORE_JST':end.isoformat()}]
            if other:
                tasks.append(dict(tasks[0], RACE_KEY='20261127-19-02',
                                  MUST_FINISH_BEFORE_JST=(end-timedelta(seconds=1)).isoformat()))
            ledger = {'PAUSE_UNTIL':{adapter.NATIONAL:end+timedelta(minutes=10)},
                      'STOPPED':False,'ACTIVE_REQUEST':None}
            store = NS(root=Path(folder), ledger=NS(state=lambda:ledger),
                       load_verified_snapshot=lambda *_:{'SNAPSHOT':{'PAYLOAD':{
                           'OPERATIONAL_DATE_JST':DAY,'PREDEADLINE_PLAN':tasks}}})
            sleeps, calls = [], []
            def sleep(seconds):
                sleeps.append(seconds)
                current[0] += timedelta(seconds=seconds + (80 if late else 0))
                if changed:
                    path.write_text('{}')
            runner = NS(store=store, client=NS(clock=lambda:current[0]), sleeper=sleep,
                        _formal_prediction_scope=lambda *a, **kw:(None,[t['RACE_KEY'] for t in tasks],None))
            def capture(_runner, **kwargs):
                calls.append((current[0], kwargs))
                return {key:{'source':adapter.BOATCAST,'snapshot_sha256':'f'*64}}
            result = {'LIVE_SOURCE_FAILOVER':{'STATUS':'ALTERNATE_INPUTS_CHECKED',
                      'MARKET_ATTEMPT_LIMIT':1,'ELIGIBLE_ODDS3T':[key],'ELIGIBLE_BEFOREINFO':[key]},
                      'STADIUM_MARKETS':{key:{'status':'INPUT_UNAVAILABLE' if attempted else
                      'ALL_ALTERNATE_PROVIDERS_PAUSED','sources':[adapter.BOATCAST]}},
                      'INDEPENDENT_PREVIEWS':{key:{'sha256':'a'*64} if preview else {'status':'INPUT_UNAVAILABLE'}}}
            adapter.retry_held_market(runner, DAY, {'ACQUIRED':[key] if acquired else []}, result,
                                      NS(capture_due=capture))
            if calls:
                self.assertEqual(calls,[(release,{'max_requests':1,'race_keys':{key},'allow_missing':True})])
                self.assertIn('snapshot_sha256',result['STADIUM_MARKETS'][key])
            return sleeps,len(calls)

    def test_unused_slot_reopens_only_after_saved_hold(self):
        self.assertEqual(self.simulate(),([89],1))
        self.assertEqual(self.simulate(remaining=58.784),([89],1))
        for code in (403,429):
            self.assertEqual(self.simulate(code=code),([],0))
        for case in ({'other':True},{'acquired':True},{'preview':True},{'attempted':True},{'remaining':10}):
            self.assertEqual(self.simulate(**case),([],0))
        self.assertEqual(self.simulate(changed=True),([89],0))
        self.assertEqual(self.simulate(late=True),([89],0))


class ExhibitionPriorityTests(unittest.TestCase):
    def test_only_reviewed_hint_changes_during_capture(self):
        def odds_missing(*args):
            return False
        packet = NS(_market_slot_available=odds_missing)
        digest = sha256(textwrap.dedent(inspect.getsource(odds_missing)).encode()).hexdigest()
        with patch.object(adapter, 'MARKET_PRIORITY_SHA', digest):
            with self.assertRaises(LookupError), adapter.exhibition_priority('2026-12-04', packet) as active:
                self.assertTrue(active)
                self.assertTrue(packet._market_slot_available(None, None, None))
                raise LookupError('packet was interrupted')
            self.assertIs(packet._market_slot_available, odds_missing)
            with adapter.exhibition_priority('2026-12-03', packet) as active:
                self.assertFalse(active)
                self.assertIs(packet._market_slot_available, odds_missing)
        with adapter.exhibition_priority('2026-12-04', packet) as active:
            self.assertFalse(active)
            self.assertIs(packet._market_slot_available, odds_missing)

    def test_held_shared_slot_returns_to_exhibition_and_never_retries_the_daily_board(self):
        day, key = '2026-12-04', '20261204-12-07'
        start = datetime.fromisoformat(day+'T17:59:04+09:00')
        release = start + timedelta(seconds=90)
        cutoff = datetime.fromisoformat(day+'T18:02:00+09:00')
        task = dict(KIND='BEFOREINFO', RACE_KEY=key, SOURCE_ID='beforeinfo-'+key,
                    MUST_FINISH_BEFORE_JST=cutoff.isoformat(), DUE_AT_JST=(cutoff-timedelta(minutes=7)).isoformat())
        morning = {'SNAPSHOT':{'PAYLOAD':{'OPERATIONAL_DATE_JST':day, 'PREDEADLINE_PLAN':[task]}}}
        for stopped, status, withdrawn in [(False,200,False),(True,200,False),(False,403,False),(False,200,True)]:
            with self.subTest(stopped=stopped, status=status, withdrawn=withdrawn), TemporaryDirectory() as tmp:
                store = NS(root=Path(tmp), load_verified_snapshot=lambda *_:morning,
                           ledger=NS(state=lambda:{'STOPPED':stopped, 'PAUSE_UNTIL':{adapter.NATIONAL:cutoff+timedelta(minutes=10)}}))
                hp=store.root/'g11/published-preview-state'/adapter.BOATCAST/'host.json'
                hp.parent.mkdir(parents=True)
                hp.write_text(json.dumps(dict(host=adapter.BOATCAST, status=status,
                              started=start.isoformat(), next=release.isoformat())))
                now=[start+timedelta(seconds=1)]
                calls=[]
                def sleep(delay):
                    calls.append(('wait',delay))
                    now[0]+=timedelta(seconds=delay)
                def packet(store_, key_, cutoff_, roster, clock):
                    self.assertEqual((key_,cutoff_,clock()),(key,cutoff,release))
                    calls.append('packet')
                    return {'SNAPSHOT':{'PAYLOAD':{'PUBLISHER':adapter.BOATCAST,
                            'CAPTURED_AT_JST':clock().isoformat()}},'SNAPSHOT_SHA256':'a'*64}
                runner=NS(store=store, client=NS(clock=lambda:now[0]), sleeper=sleep,
                          _formal_prediction_scope=lambda *_a,**_kw:(None,[key],None))
                previews={key:{'status':'INPUT_UNAVAILABLE','reason':'PREVIEW_WINDOW'}}
                result={'LIVE_SOURCE_FAILOVER':{'STATUS':'ALTERNATE_INPUTS_CHECKED','MARKET_ATTEMPT_LIMIT':1,
                        'ELIGIBLE_ODDS3T':[key],'ELIGIBLE_BEFOREINFO':[key]},'INDEPENDENT_PREVIEWS':previews,
                        'STADIUM_MARKETS':{key:{'status':'ALL_ALTERNATE_PROVIDERS_PAUSED','sources':[adapter.BOATCAST]}}}
                with patch.object(adapter.importlib,'import_module',return_value=NS(load_verified=lambda *_:withdrawn)):
                    adapter.recheck_exhibition(runner,day,{'ACQUIRED':[]},result,NS(due_observation=packet),
                                               NS(race_roster=lambda *_:{}),hp.read_bytes(),(lambda:False) if stopped else None)
                adapter.retry_held_market(runner,day,{'ACQUIRED':[]},result,NS())
                if status == 403:
                    self.assertEqual(calls,[])
                elif withdrawn:
                    self.assertEqual(calls,[('wait',89.0)])
                else:
                    self.assertEqual(calls,[('wait',89.0),'packet'])
                    self.assertEqual(previews[key]['source'],adapter.BOATCAST)


class ScopeTests(unittest.TestCase):
    def test_actual_incident_is_scoped_without_state_mutation(self):
        store,state,events,morning,now = fixture()
        before = deepcopy((state,events,morning))
        proof = adapter.stop_scope(store,DAY,now)
        self.assertTrue(proof['native_stopped'])
        self.assertEqual(proof['market_attempt_limit'],1)
        self.assertEqual((state,events,morning),before)

    def test_wrong_or_unknown_incident_is_closed(self):
        cases = [lambda s,e,m:s.update(STOPPED=False),
                 lambda s,e,m:s.update(REQUEST_POLICY='legacy'),
                 lambda s,e,m:s.update(ACTIVE_REQUEST={'REQUEST_ID':'busy'}),
                 lambda s,e,m:s['REFUSAL_RECOVERY'].update(ATTEMPT_COUNT=True),
                 lambda s,e,m:s['REFUSAL_RECOVERY'].update(ATTEMPT_COUNT=0),
                 lambda s,e,m:s['REFUSAL_RECOVERY'].update(STATUS='COOLDOWN'),
                 lambda s,e,m:e[-1]['PAYLOAD'].update(OUTCOME='HTTP_429',HTTP_STATUS=429),
                 lambda s,e,m:e[-2]['PAYLOAD'].update(HOST='other.example'),
                 lambda s,e,m:e[-2]['PAYLOAD'].update(URL_SHA256='0'*64),
                 lambda s,e,m:e[1]['PAYLOAD'].update(OUTCOME='HTTP_5XX',HTTP_STATUS=503),
                 lambda s,e,m:e[-1]['PAYLOAD'].update(REQUEST_ID='mismatch'),
                 lambda s,e,m:m.update(OPERATIONAL_DATE_JST='2026-11-26'),
                 lambda s,e,m:m['PREDEADLINE_PLAN'].append(deepcopy(m['PREDEADLINE_PLAN'][0])),
                 lambda s,e,m:m['PREDEADLINE_PLAN'][0].update(KIND='ODDS3T')]
        for mutate in cases:
            with self.subTest(case=cases.index(mutate)):
                store,state,events,morning,now=fixture();mutate(state,events,morning)
                with self.assertRaises((ValueError,KeyError)):
                    adapter.stop_scope(store,DAY,now)

    def test_prior_or_other_day_and_non_jst_closed(self):
        for day,now in [('2026-11-26',datetime(2026,11,26,23,54,tzinfo=JST)),
                        ('2026-11-28',datetime(2026,11,28,23,54,tzinfo=JST)),
                        (DAY,datetime(2026,11,27,14,54,tzinfo=timezone.utc))]:
            store,*_=fixture()
            with self.assertRaises(ValueError):adapter.stop_scope(store,day,now)

    def test_pre_effective_does_not_import_private_sources(self):
        with patch.object(importlib,'import_module',side_effect=AssertionError('private import')):
            with adapter.context('2026-11-26'):pass

    def test_missing_module_keeps_primary_operational(self):
        with patch.object(importlib,'import_module',side_effect=ImportError('not installed')):
            with adapter.context(DAY):pass


class TransformTests(unittest.TestCase):
    def test_unknown_future_capture_shape_is_noop(self):
        with patch.object(adapter.importlib,'import_module',return_value=NS()):
            with adapter.context(DAY):
                pass

    def test_unknown_future_reader_returns_native_without_mutating_any_reader(self):
        native = lambda *_: {'LIVE_SOURCE_FAILOVER': {'STATUS':'GLOBAL_STOPPED'}}
        modules = {short:NS(**{name:(native if short=='live_source_failover_v1' else lambda:None)})
                   for short,(name,_,_) in adapter.FUNCTIONS.items()}
        modules['venue_market_v1'].PROVIDERS = {adapter.BOATCAST:None,'www.omurakyotei.jp':None}
        def imported(name):
            return modules.get(name.rsplit('.',1)[-1],NS(read=lambda:None))
        runner = NS(store=NS(),client=NS(clock=lambda:None))
        with patch.object(adapter.importlib,'import_module',side_effect=imported), \
                patch.object(adapter,'stop_scope',return_value={'day':DAY}):
            with adapter.context(DAY):
                result = modules['live_source_failover_v1'].capture(runner,{})
            self.assertIs(modules['live_source_failover_v1'].capture,native)
        self.assertEqual(result,native())
        self.assertFalse(hasattr(modules['published_preview_v1'],'_read'))

    def test_only_stopped_subscripts_and_reviewed_boatcast_import_change(self):
        tree=ast.parse("def f():\n from . import boatcast_preview_v1 as boatcast\n return state['STOPPED'], state['PAUSE_UNTIL']\n")
        transform=adapter._Scoped();tree=transform.visit(tree)
        self.assertEqual(transform.count,1)
        text=ast.unparse(ast.fix_missing_locations(tree))
        self.assertIn('_independent_blocked()',text)
        self.assertIn("state['PAUSE_UNTIL']",text)
        self.assertIn('boatcast = _independent_boatcast',text)


class HoldTests(unittest.TestCase):
    def exercise(self, *, seconds=90, remaining=300, status=200, altered=False, saved=False):
        with TemporaryDirectory() as tmp:
            store,_,_,morning,now=fixture();store.root=Path(tmp)
            clock={'now':now};proof={'day':DAY};sleeps=[];calls=[]
            cutoff=now+timedelta(seconds=remaining)
            morning['PREDEADLINE_PLAN'][0]['MUST_FINISH_BEFORE_JST']=cutoff.isoformat()
            path=store.root/'g11/published-preview-state'/adapter.BOATCAST/'host.json'
            path.parent.mkdir(parents=True)
            host={'next':(now+timedelta(seconds=seconds)).isoformat(),'status':status,'race':KEY,'source':'raw-sha'}
            path.write_text(json.dumps(host))
            if saved:
                target=store.root/'snapshots/predeadline'/('published-exhibition-'+KEY+'.json')
                target.parent.mkdir(parents=True);target.write_text('{}')
            def sleep(value):
                sleeps.append(value);clock['now']+=timedelta(seconds=value)
                if altered:path.write_text(json.dumps({**host,'status':403}))
            runner=NS(store=store,client=NS(clock=lambda:clock['now']),sleeper=sleep)
            checked={'SNAPSHOT':{'SOURCE_RECEIPTS':[{'SOURCE_ID':'raw-sha'}]}}
            def capture(*a,**kw):calls.append(kw);return {KEY:{'sha256':'verified'}}
            modules={'venue_market_v1':NS(recheck=lambda *a:checked),
                     'published_preview_v1':NS(race_roster=lambda *a:{}),
                     'scoped_preview':NS(capture_missing=capture)}
            result={'LIVE_SOURCE_FAILOVER':{'ELIGIBLE_BEFOREINFO':[KEY]},
                    'STADIUM_MARKETS':{KEY:{'source':adapter.BOATCAST,'captured_at':now.isoformat()}}}
            with patch.object(adapter,'stop_scope',return_value=proof):
                try:adapter._wait_for_packet(runner,result,modules,proof)
                except ValueError:
                    if not altered:raise
            return sleeps,calls,result

    def test_existing_90s_hold_waits_in_bounded_chunks_then_rechecks_once(self):
        sleeps,calls,result=self.exercise()
        self.assertEqual(sleeps,[60,30]);self.assertEqual(len(calls),1)
        self.assertEqual(calls[0],{'race_keys':{KEY},'allow_missing':True})
        self.assertEqual(result['INDEPENDENT_PREVIEWS'][KEY]['sha256'],'verified')

    def test_extended_refusal_short_deadline_and_saved_preview_do_not_wait(self):
        for kwargs in [dict(seconds=91),dict(status=403),dict(remaining=269),dict(saved=True)]:
            with self.subTest(kwargs=kwargs):
                sleeps,calls,_=self.exercise(**kwargs);self.assertEqual((sleeps,calls),([],[]))

    def test_changed_provider_hold_cannot_issue_packet(self):
        sleeps,calls,_=self.exercise(altered=True)
        self.assertEqual(sleeps,[60]);self.assertEqual(calls,[])


if __name__=='__main__':unittest.main()
