"""Delivery fault injection uses isolated fixture state and a staged Site double."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import daily_runtime_bootstrap_v1 as bootstrap
import daily_runtime_delivery_v1 as delivery
import hot_delta_transport_v1 as hot
from g11.relay import daily_runtime_authority_v1 as d
from g11.relay.test_daily_runtime_authority_v1 import Scenario, DAY


class StagedSite:
    def __init__(self, scenario, *, failure=None):
        self.scenario = scenario
        self.feed = copy.deepcopy(scenario.settlement())
        self.feed["stage"] = "PREDEADLINE"
        self.feed["daily_runtime"] = d.feed_binding(scenario.authority, "PREDEADLINE")
        self.feed["counts"].update(results=0, pending=1)
        for row in self.feed["races"]:
            for field in ("result_trifecta", "payout", "research_finance", "result_meta"):
                row.pop(field, None)
        self.sha = "f"*64
        self.manifest = None
        self.chunks = {}
        self.actions = []
        self.failure = failure
        self.failed = False
        self.commits = 0

    def fetch(self, url):
        data = hot.compact(self.feed)
        headers = {"x-g11-source-feed-sha256": self.sha, "x-g11-feed-sha256": hot.hash_bytes(data),
                   "x-g11-daily-authority-sha256": self.scenario.authority["authority_sha256"]}
        if self.feed.get("transport"):
            headers["x-g11-canonical-feed-sha256"] = self.feed["transport"]["canonical_feed_sha256"]
        return copy.deepcopy(self.feed), headers, data

    def post(self, origin, token, payload, endpoint):
        self.actions.append(copy.deepcopy(payload))
        action = payload["ACTION"]
        if self.failure == "chunk" and action == "CHUNK" and not self.failed:
            self.failed = True
            # A staged chunk failure never publishes any NIGHT content.
            assert self.feed["stage"] == "PREDEADLINE"
            raise RuntimeError("INJECTED_DELIVERY_FAILURE")
        if action == "MANIFEST":
            if self.manifest is not None:
                assert payload == self.manifest
            self.manifest = payload
        elif action == "CHUNK":
            assert payload["MANIFEST_SHA256"] == self.manifest["MANIFEST_SHA256"]
            self.chunks[payload["CHUNK_INDEX"]] = payload
        elif action == "COMMIT":
            assert payload["MANIFEST_SHA256"] == self.manifest["MANIFEST_SHA256"]
            if self.feed["stage"] != "NIGHT":
                assert len(self.chunks) == self.manifest["CHUNK_COUNT"]
                feed = self.scenario.settlement()
                manifest = self.manifest
                feed["transport"] = {"night_transaction_id": manifest["NIGHT_TRANSACTION_ID"],
                    "night_manifest_sha256": manifest["MANIFEST_SHA256"],
                    "canonical_feed_sha256": manifest["CANONICAL_FEED_SHA256"],
                    "night_checkpoint_sha256": manifest["CHECKPOINT_SHA256"],
                    "daily_authority_sha256": manifest["DAILY_AUTHORITY_SHA256"]}
                self.feed = feed
                self.sha = hot.hash_bytes(hot.compact(feed))
                self.commits += 1
            if self.failure == "commit-ack" and not self.failed:
                self.failed = True
                raise RuntimeError("INJECTED_COMMIT_ACK_LOSS")
            return {"status": "PASS", "payload_sha256": self.sha}
        return {"status": "PASS"}


class MorningRejectionTests(unittest.TestCase):
    def test_saved_morning_rejection_reports_only_safe_code_and_keeps_bytes(self):
        for server_error, expected in [("FEED_DATE", "FEED_DATE"),
                                       ("Bearer sensitive-response", "UNCLASSIFIED")]:
            with self.subTest(error=expected), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "feed.json"
                original = b'{"operational_date_jst":"2026-11-08"}'
                source.write_bytes(original)
                def rejected(command, **kwargs):
                    Path(command[command.index("--output") + 1]).write_text(json.dumps({"error":server_error}))
                    return subprocess.CompletedProcess([], 0, stdout="400")
                with patch.object(delivery.hot, "project_morning_base"), patch.object(delivery, "optional_deme_projection", return_value=None), patch.object(delivery.subprocess, "run", side_effect=rejected):
                    with self.assertRaisesRegex(RuntimeError, "^DAILY_MORNING_HTTP_REJECTED:HTTP_400:"+expected+"$"):
                        delivery.send_morning(source, json.loads(original), {}, delivery.ORIGIN, "test-token")
                self.assertEqual(source.read_bytes(), original)


class DailyDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.s = Scenario(self.root / "fixture")
        self.checkpoint = self.s.checkpoint()
        self.original = self.s.feed_path.read_bytes()
        self.work = self.root / "delivery"
        self.work.mkdir()
        self.cwd = Path.cwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, self.cwd)
        self.env = patch.dict(os.environ, {"G11_SYNC_OIDC": "fixture-token"})
        self.env.start()
        self.addCleanup(self.env.stop)


    def test_idle_live_research_accepts_only_verified_published_morning(self):
        import io
        from unittest.mock import Mock
        import deme_research_delivery_v1 as research
        feed = copy.deepcopy(StagedSite(self.s).feed)
        feed['stage'] = 'MORNING'
        feed['daily_runtime'] = d.feed_binding(self.s.authority, 'MORNING')
        self.s.feed_path.write_bytes(hot.compact(feed))
        receipt = dict(schema='G11_DAILY_SITE_DELIVERY_RECEIPT_V1',
            operational_date_jst=DAY, phase='MORNING',
            authority_sha256=self.s.authority['authority_sha256'],
            runtime_source_sha=self.s.authority['runtime_source_sha'],
            site_payload_sha256='a'*64, http_success=True, site_get_readback='PASS')
        receipt['receipt_sha256'] = research.sha(research.compact(receipt))
        path = d.day_root(self.s.state, DAY)/'delivery/MORNING'/('a'*64+'.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(research.compact(receipt))
        before = {str(p):p.read_bytes() for p in self.s.state.rglob('*') if p.is_file()}
        env = dict(RESEARCH_CHECKPOINT_VERIFIED='true', G11_APP_ORIGIN=delivery.ORIGIN,
            ACTIONS_ID_TOKEN_REQUEST_URL='https://oidc.invalid/?test=1',
            ACTIONS_ID_TOKEN_REQUEST_TOKEN='synthetic', G11_OIDC_AUDIENCE='synthetic')
        opener = Mock(side_effect=lambda *a, **kw: io.BytesIO(b'{"value":"synthetic"}'))
        sender = Mock(return_value={'status':'PASS'})
        with patch.dict(os.environ, env):
            value = research.publish_persisted_live(self.s.state, self.s.feed_path,
                opener=opener, publisher=sender)
        self.assertEqual(value['status'], 'PASS')
        sender.assert_called_once()
        self.assertEqual(before, {str(p):p.read_bytes() for p in self.s.state.rglob('*') if p.is_file()})
        for field, bad in [('authority_sha256','b'*64),('site_get_readback','FAIL'),
                           ('operational_date_jst','2026-01-01'),('receipt_sha256','0'*64)]:
            changed = dict(receipt); changed[field] = bad
            if field != 'receipt_sha256':
                changed['receipt_sha256'] = research.sha(research.compact(
                    {k:v for k,v in changed.items() if k != 'receipt_sha256'}))
            path.write_bytes(research.compact(changed))
            opener.reset_mock()
            with patch.dict(os.environ, env), self.assertRaises(ValueError):
                research.publish_persisted_live(self.s.state, self.s.feed_path, opener=opener)
            opener.assert_not_called()
        path.unlink()
        with patch.dict(os.environ, env), self.assertRaises(ValueError):
            research.publish_persisted_live(self.s.state, self.s.feed_path, opener=opener)

    def test_live_reuses_the_exact_verified_post_write_readback_and_still_binds_daily_authority(self):
        site=StagedSite(self.s);self.s.feed_path.write_bytes(hot.compact(site.feed))
        verified=site.fetch('read-only-fixture')
        with patch.object(hot,'publish',return_value=verified),patch.object(hot,'fetch') as extra:
            receipt=delivery.deliver(self.s.state,self.s.feed_path,delivery.ORIGIN,include_optional_inputs=False)
        extra.assert_not_called();self.assertEqual(receipt['site_get_readback'],'PASS')
        self.assertEqual(receipt['site_get_sha256'],hot.hash_bytes(verified[2]))
        for change in ('raw-hash','daily-authority'):
            feed,headers,raw=copy.deepcopy(verified)
            if change=='raw-hash':raw+=b' '
            else:
                feed['daily_runtime']['authority_sha256']='0'*64;raw=hot.compact(feed)
                headers['x-g11-feed-sha256']=hot.hash_bytes(raw)
            with self.subTest(change=change),patch.object(hot,'publish',return_value=(feed,headers,raw)), \
                    patch.object(hot,'fetch') as extra,self.assertRaises(RuntimeError):
                delivery.deliver(self.s.state,self.s.feed_path,delivery.ORIGIN,attempts=1,include_optional_inputs=False)
            extra.assert_not_called()


    def test_optional_readback_evidence_failure_does_not_retry_verified_delivery(self):
        site = StagedSite(self.s)
        self.s.feed_path.write_bytes(hot.compact(site.feed))
        verified = site.fetch("read-only-fixture")

        def unavailable(state, feed, raw, authority, receipt, implementation, at):
            path = implementation.day_root(state, DAY) / "delivery/PREDEADLINE" / (
                receipt["site_payload_sha256"] + ".json")
            self.assertEqual(json.loads(path.read_bytes()), receipt)
            raise RuntimeError("Bearer fixture-sensitive-error")

        with patch.object(delivery.hot, "publish", return_value=verified) as send, \
                patch.object(delivery.hot, "fetch") as fetch, \
                patch.object(delivery, "remember_first_live_readback",
                             side_effect=unavailable) as evidence, \
                patch("builtins.print") as output:
            receipt = delivery.deliver(
                self.s.state, self.s.feed_path, delivery.ORIGIN,
                include_optional_inputs=False)
        self.assertEqual(receipt["site_get_readback"], "PASS")
        send.assert_called_once()
        evidence.assert_called_once()
        fetch.assert_not_called()
        logged = repr(output.call_args_list)
        self.assertIn("FIRST_READBACK_EVIDENCE_UNAVAILABLE", logged)
        self.assertNotIn("fixture-sensitive-error", logged)

    def test_C_chunk_failure_retries_checkpoint_transport_only(self):
        site = StagedSite(self.s, failure="chunk")
        # Any attempt to settle after checkpoint creation is a regression.
        site.scenario.settlement = lambda: json.loads(self.original)
        with patch.object(hot, "fetch", site.fetch), patch.object(hot, "post", site.post):
            result = delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        self.assertEqual(site.commits, 1)
        manifests = [x for x in site.actions if x["ACTION"] == "MANIFEST"]
        self.assertEqual(len(manifests), 2)
        self.assertEqual(manifests[0], manifests[1])
        self.assertEqual(result["daily_operation_complete"], "PASS")
        self.assertEqual(self.s.feed_path.read_bytes(), self.original)
        self.assertEqual(d.read_checkpoint(self.s.state, DAY), self.checkpoint)

    def test_committed_ack_loss_repeats_only_commit_and_get(self):
        site = StagedSite(self.s, failure="commit-ack")
        site.scenario.settlement = lambda: json.loads(self.original)
        with patch.object(hot, "fetch", site.fetch), patch.object(hot, "post", site.post):
            delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        self.assertEqual(site.commits, 1)
        self.assertEqual([x["ACTION"] for x in site.actions].count("MANIFEST"), 1)
        self.assertEqual([x["ACTION"] for x in site.actions].count("COMMIT"), 2)

    def test_delivery_retry_is_bounded_and_never_rewrites_checkpoint(self):
        site = StagedSite(self.s)
        with patch.object(hot, "fetch", site.fetch), patch.object(hot, "post", side_effect=RuntimeError("HTTP_503")) as send:
            with self.assertRaisesRegex(RuntimeError, "HTTP_503"):
                delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(d.read_checkpoint(self.s.state, DAY), self.checkpoint)
        self.assertFalse((d.day_root(self.s.state, DAY) / "daily-operation-complete.json").exists())

    def test_html_response_retries_without_checkpoint_mutation(self):
        site = StagedSite(self.s)
        responses = [json.JSONDecodeError("HTML gateway response", "<html>", 0)]
        def fetch(url):
            if responses:
                raise responses.pop()
            return site.fetch(url)
        with patch.object(hot, "fetch", fetch), patch.object(hot, "post", site.post):
            delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        self.assertEqual(site.commits, 1)
        self.assertEqual(d.read_checkpoint(self.s.state, DAY), self.checkpoint)

    def test_process_failure_never_exposes_transport_token(self):
        site = StagedSite(self.s)
        error = subprocess.CalledProcessError(28, ["curl", "Authorization: Bearer fixture-token"])
        with patch.object(hot, "fetch", site.fetch), patch.object(hot, "post", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "TRANSPORT_PROCESS_FAILURE:28") as captured:
                delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        self.assertNotIn("fixture-token", str(captured.exception))
        self.assertTrue(captured.exception.__suppress_context__)

    def test_authority_and_checkpoint_tampering_stop_before_network(self):
        (d.day_root(self.s.state, DAY) / "night-feed.json").write_bytes(b"tampered")
        with patch.object(hot, "post") as send:
            with self.assertRaisesRegex(RuntimeError, "HASH_MISMATCH"):
                delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        send.assert_not_called()

    def test_site_wrong_authority_and_canonical_hash_fail_closed(self):
        site = StagedSite(self.s)
        site.feed["daily_runtime"]["authority_sha256"] = "0"*64
        with patch.object(hot, "fetch", site.fetch), patch.object(hot, "post") as send:
            with self.assertRaisesRegex(RuntimeError, "AUTHORITY_MISMATCH"):
                delivery.deliver(self.s.state, self.s.feed_path, delivery.ORIGIN, pause=lambda _: None)
        send.assert_not_called()

    def test_research_main_unavailable_restore_never_requests_checkout(self):
        shutil.rmtree(self.s.main)
        result = bootstrap.prepare(self.s.state, DAY, "night", self.root / "frozen-private")
        self.assertEqual(result["checkout_candidate"], "false")
        self.assertEqual(result["authority_sha256"], self.s.authority["authority_sha256"])
        self.assertTrue((self.root / "frozen-private/g11/relay/daily_runtime_authority_v1.py").is_file())

    def test_no_authority_cannot_fallback_to_main_at_night(self):
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_UNKNOWN"):
            bootstrap.prepare(self.root / "unknown", DAY, "night", self.root / "fallback")
        self.assertFalse((self.root / "fallback").exists())

    def test_phase_binding_is_preserved_by_bounded_morning_projection(self):
        feed = json.loads(self.original)
        feed["stage"] = "MORNING"
        feed["daily_runtime"] = d.feed_binding(self.s.authority, "MORNING")
        path = self.work / "morning.json"
        path.write_bytes(hot.compact(feed))
        hot.project_morning_base(path)
        self.assertEqual(json.loads(path.read_bytes())["daily_runtime"], feed["daily_runtime"])
        baseline = json.loads(path.read_bytes())
        receipt = {"schema": "G11_P3_DEME_DISCOVERY_V1", "available": True,
                   "counts": {"discovery": 0, "validating": 0, "review": 0},
                   "candidates": [], "production_mutated": False}
        path.write_bytes(hot.compact(feed))
        hot.project_morning_base(path, receipt)
        projected = json.loads(path.read_bytes())
        self.assertEqual(projected.pop("deme_discovery"), receipt)
        self.assertEqual(projected, baseline)
        path.write_bytes(hot.compact(feed))
        hot.project_morning_base(path, {"oversized": "x" * 1_600_000})
        self.assertEqual(json.loads(path.read_bytes()), baseline)

    def test_manifest_binds_full_canonical_checkpoint_sha(self):
        site = StagedSite(self.s)
        delta = hot.create_delta(json.loads(self.original), site.feed, site.sha)
        manifest, chunks = hot.night_chunks(delta, json.loads(self.original), self.checkpoint)
        self.assertEqual(manifest["CANONICAL_FEED_SHA256"], hot.hash_bytes(self.original))
        self.assertEqual(manifest["DAILY_AUTHORITY_SHA256"], self.s.authority["authority_sha256"])
        self.assertEqual(manifest["CHECKPOINT_SHA256"], self.checkpoint["checkpoint_sha256"])
        self.assertTrue(all(len(hot.compact(chunk)) <= hot.NIGHT_HARD_CHUNK_BYTES for chunk in chunks))


# Rescue fixtures are synthetic. They do not read production state or execute models.
from datetime import datetime as _rescue_datetime
import hashlib as _rescue_hashlib

RESCUE_DAY = '2026-10-06'
RESCUE_KEY = '20261006-01-01'  # Synthetic fixture, not a saved prediction.
RESCUE_ORIGIN = 'https://example.invalid'

def _rescue_compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()

def _rescue_digest(value):
    return _rescue_hashlib.sha256(value).hexdigest()

class RescueFixedClock(_rescue_datetime):
    @classmethod
    def now(cls, tz=None):
        return _rescue_datetime.fromisoformat('2026-10-06T11:55:00+09:00').astimezone(tz)

class RescueTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        oldcwd = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, oldcwd)
        self.state = self.root/'state'
        (self.state/'rescue').mkdir(parents=True)
        Path('.relay-output').mkdir()
        self.feed_path = self.root/'incoming.json'
        cert = {'schema':'G11_SAME_DAY_RESCUE_BOUNDARY_V1', 'operational_date_jst':RESCUE_DAY,
                'canonical_morning_promoted':False, 'research_eligible':False}
        cert['authority_sha256'] = _rescue_digest(json.dumps(cert, ensure_ascii=False, sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode())
        (self.state/'rescue/boundary.json').write_bytes(_rescue_compact(cert))
        self.p3 = {'snapshot_sha256':'1'*64, 'captured_at_jst':'2026-10-06T11:54:00+09:00',
                   'odds_captured_at_jst':'2026-10-06T11:54:01+09:00',
                   'practical_bets':['1-2-3'], 'production_points':1,
                   'best_ev':None, 'best_ev_bet':None, 'value_bets':[], 'legacy_odds_merit':'TEST'}
        self.morning = {'snapshot_sha256':'2'*64, 'practical_bets':['1-3-2'],
                        'locked_at_jst':'2026-10-06T09:00:00+09:00'}
        self.live = {'snapshot_sha256':'3'*64, 'practical_bets':['1-2-3'],
                     'locked_at_jst':'2026-10-06T11:54:03+09:00', 'buy_count':1}
        row = {'key':RESCUE_KEY, 'deadline_jst':'2026-10-06T12:00:00+09:00',
               'research_eligible':False, 'formal_status':'EXCLUDED',
               'same_day_rescue_lock':{'p3_snapshot_sha256':'4'*64},
               'p3_snapshot_sha256':'4'*64, 'practical_bets':['1-3-2'], 'production_points':1,
               'abeken_shadow':{'v53':{'morning':copy.deepcopy(self.morning), 'live':None}}}
        self.accepted = {'operational_date_jst':RESCUE_DAY, 'SNAPSHOT_CLASS':'SAME_DAY_RESCUE_BOUNDARY',
                         'same_day_rescue':{'authority_sha256':cert['authority_sha256']},
                         'races':[row], 'source':{}, 'generated_at_jst':'2026-10-06T09:00:00+09:00'}
        self.incoming = {'operational_date_jst':RESCUE_DAY, 'SNAPSHOT_CLASS':'TODAY_ONLY_RESCUE_PREDEADLINE',
                         'CANONICAL_MORNING_PROMOTED':False, 'RESEARCH_ELIGIBLE_AS_MORNING':False,
                         'source':{}, 'generated_at_jst':'2026-10-06T11:54:05+09:00',
                         'races':[copy.deepcopy(row)]}
        self.newrow = self.incoming['races'][0]
        self.newrow['today_rescue'] = {'status':'LOCKED','p3_snapshot_sha256':'1'*64}
        self.newrow['predeadline'] = copy.deepcopy(self.p3)
        self.newrow['abeken_shadow']['v53']['live'] = copy.deepcopy(self.live)
        self.site = copy.deepcopy(self.accepted)
        self.posted = []
        self.readback_corrupt = None
        self.clock_patch = patch.object(delivery, 'datetime', RescueFixedClock)
        self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)
        self.fetch_patch = patch.object(delivery.hot, 'fetch', side_effect=self.fetch)
        self.fetch_patch.start()
        self.addCleanup(self.fetch_patch.stop)
        self.run_patch = patch.object(subprocess,'run',side_effect=self.send)
        self.run_patch.start()
        self.addCleanup(self.run_patch.stop)
        self.env = patch.dict(os.environ,{'G11_SYNC_OIDC':'synthetic-token-only','GITHUB_OUTPUT':''})
        self.env.start()
        self.addCleanup(self.env.stop)

    def fetch(self, url):
        value = copy.deepcopy(self.site)
        if self.posted and self.readback_corrupt:
            self.readback_corrupt(value)
        raw = _rescue_compact(value)
        source_sha = _rescue_digest(_rescue_compact(self.posted[-1])) if self.posted else _rescue_digest(_rescue_compact(self.site))
        return value, {'x-g11-source-feed-sha256':source_sha, 'x-g11-feed-sha256':_rescue_digest(raw)}, raw

    def send(self, args, **kwargs):
        path = Path(args[args.index('--data-binary')+1][1:])
        data = path.read_bytes()
        self.site = json.loads(data)
        self.posted.append(copy.deepcopy(self.site))
        Path(args[args.index('--output')+1]).write_bytes(_rescue_compact({'status':'PASS','payload_sha256':_rescue_digest(data)}))
        return subprocess.CompletedProcess(args,0,'200','')

    def invoke(self):
        self.feed_path.write_bytes(_rescue_compact(self.incoming))
        return delivery.deliver_rescue_predeadline(self.state,self.feed_path,RESCUE_ORIGIN)

    def prior_p3(self):
        self.site['races'][0]['predeadline'] = copy.deepcopy(self.p3)
        self.accepted = copy.deepcopy(self.site)

    def test_p3_and_v4_can_arrive_together(self):
        self.invoke()
        self.assertEqual(self.site['races'][0]['predeadline'],self.p3)
        self.assertEqual(self.site['races'][0]['abeken_shadow']['v53']['live'],self.live)

    def test_v4_can_arrive_after_already_published_p3(self):
        self.prior_p3()
        self.invoke()
        self.assertEqual(self.site['races'][0]['abeken_shadow']['v53']['live'],self.live)
        self.assertEqual(self.site['races'][0]['predeadline'],self.p3)

    def test_existing_v4_must_not_change(self):
        self.prior_p3()
        self.site['races'][0]['abeken_shadow']['v53']['live'] = copy.deepcopy(self.live)
        self.newrow['abeken_shadow']['v53']['live']['practical_bets'] = ['1-3-2']
        with self.assertRaisesRegex(RuntimeError,'RESCUE_V4_LIVE_LOCK_CHANGED'):
            self.invoke()
        self.assertEqual(self.posted,[])

    def test_missing_v4_on_readback_is_not_pass(self):
        def remove(value):
            value['races'][0]['abeken_shadow']['v53']['live'] = None
        self.readback_corrupt = remove
        with self.assertRaisesRegex(RuntimeError,'RESCUE_V4_READBACK_LOCK'):
            self.invoke()
        self.assertFalse((self.state/'rescue/predeadline-delivery.json').exists())

    def test_new_v4_after_deadline_rejected(self):
        self.prior_p3()
        self.site['races'][0]['deadline_jst'] = '2026-10-06T11:54:59+09:00'
        self.newrow['deadline_jst'] = self.site['races'][0]['deadline_jst']
        with self.assertRaisesRegex(RuntimeError,'RESCUE_LIVE_PROOF_INVALID'):
            self.invoke()
        self.assertEqual(self.posted,[])

    def test_new_v4_requires_same_morning(self):
        self.prior_p3()
        self.newrow['abeken_shadow']['v53']['morning']['snapshot_sha256'] = '9'*64
        with self.assertRaisesRegex(RuntimeError,'RESCUE_V4_MORNING_CHANGED'):
            self.invoke()
        self.assertEqual(self.posted,[])

    def test_missing_p3_proof_cannot_publish_late_v4(self):
        self.prior_p3()
        self.newrow['today_rescue']['p3_snapshot_sha256'] = '9'*64
        with self.assertRaisesRegex(RuntimeError,'RESCUE_LIVE_PROOF_INVALID'):
            self.invoke()
        self.assertEqual(self.posted,[])

    def test_existing_p3_must_not_change(self):
        self.prior_p3()
        self.newrow['predeadline']['practical_bets'] = ['1-3-2']
        with self.assertRaisesRegex(RuntimeError,'RESCUE_LIVE_LOCK_CHANGED'):
            self.invoke()
        self.assertEqual(self.posted,[])

    def test_morning_survives_append(self):
        self.invoke()
        result = self.site['races'][0]
        original = self.accepted['races'][0]
        for field in ('practical_bets','p3_snapshot_sha256','same_day_rescue_lock','formal_status','research_eligible','production_points'):
            self.assertEqual(result[field],original[field])
        self.assertEqual(result['abeken_shadow']['v53']['morning'], self.morning)
        self.assertFalse((self.state/'daily-runtime').exists())

    def test_morning_corruption_on_readback_is_not_pass(self):
        self.readback_corrupt = lambda v: v['races'][0].update(p3_snapshot_sha256='9'*64)
        with self.assertRaisesRegex(RuntimeError,'RESCUE_MORNING_READBACK_LOCK'):
            self.invoke()

    def test_retained_live_and_no_new_are_explicit(self):
        self.prior_p3()
        self.site['races'][0]['abeken_shadow']['v53']['live'] = copy.deepcopy(self.live)
        self.site['races'][0]['deadline_jst'] = '2026-10-06T11:54:59+09:00'
        self.newrow['deadline_jst'] = self.site['races'][0]['deadline_jst']
        result = self.invoke()
        self.assertEqual(result['delivery_state'],'NO_NEW_LOCKS')
        self.assertEqual(result['new_live_locks'],[])
        self.assertEqual(result['new_v4_live_locks'],[])
        self.assertEqual(result['verified_p3_live_count'],1)
        self.assertEqual(result['verified_v4_live_count'],1)


class ResearchDeltaTest(unittest.TestCase):
    def setUp(self):
        self.accepted = {'operational_date_jst': '2026-10-13', 'stage': 'PREDEADLINE',
            'source': {'run_id': 10}, 'generated_at_jst': '2026-10-13T08:00:00+09:00',
            'counts': {'races': 1}, 'abeken': {'updated_at_jst': 'unchanged'},
            'races': [{'key': '20261013-01-01', 'p3_snapshot_sha256': 'a'*64,
                       'result_trifecta': None, 'practical_bets': ['1-2-3']}]}
        self.incoming = copy.deepcopy(self.accepted)
        self.incoming.update(source={'run_id': 20}, generated_at_jst='2026-10-13T09:00:00+09:00')
        self.research = {'schema': 'G11_P3_DEME_DISCOVERY_V1', 'available': True,
            'production_mutated': False, 'updated_at': '2026-10-13T09:01:00+09:00',
            'counts': {'discovery': 0, 'validating': 0, 'review': 0}, 'candidates': []}

    def test_metadata_only_excludes_production_fields(self):
        before = copy.deepcopy((self.incoming, self.accepted))
        delta = hot.create_delta(self.incoming, self.accepted, 'b'*64, self.research)
        self.assertEqual(delta['RACES'], [])
        self.assertEqual(delta['TOP_LEVEL'], {'deme_discovery': self.research})
        self.assertEqual((self.incoming, self.accepted), before)

    def test_missing_or_identical_projection_is_noop(self):
        self.assertEqual(hot.create_delta(self.incoming, self.accepted, 'b'*64)['TOP_LEVEL'], {})
        self.accepted['deme_discovery'] = self.research
        self.assertEqual(hot.create_delta(self.incoming, self.accepted, 'b'*64, self.research)['TOP_LEVEL'], {})

    def test_normal_race_delta_retains_existing_transport(self):
        self.incoming['races'][0]['odds_captured_at_jst'] = '2026-10-13T09:00:00+09:00'
        delta = hot.create_delta(self.incoming, self.accepted, 'b'*64, self.research)
        self.assertEqual(len(delta['RACES']), 1)
        self.assertEqual(delta['TOP_LEVEL']['source'], self.incoming['source'])
        self.assertEqual(delta['TOP_LEVEL']['deme_discovery'], self.research)

    def _publish(self, mutated=False, same=False):
        if same:
            self.accepted['deme_discovery'] = self.research
        readback = copy.deepcopy(self.accepted)
        readback['deme_discovery'] = self.research
        readback['transport'] = {'latest_sequence': 20001}
        if mutated:
            readback['generated_at_jst'] = self.incoming['generated_at_jst']
        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                Path('.relay-output').mkdir()
                Path('incoming.json').write_text(json.dumps(self.incoming))
                Path('.relay-output/hot-delta-response.json').write_text(json.dumps({'status': 'PASS', 'payload_sha256': 'c'*64}))
                reads = [(self.accepted, {'x-g11-source-feed-sha256': 'b'*64}, b''),
                         (readback, {'x-g11-source-feed-sha256': 'c'*64}, hot.compact(readback))]
                with patch.object(hot, 'fetch', side_effect=reads), patch.object(hot.subprocess, 'run') as run, patch.dict(os.environ, {'GITHUB_OUTPUT': 'output', 'G11_SYNC_OIDC': 'test-only'}):
                    run.return_value.stdout = '200'
                    hot.publish(Path('incoming.json'), 'https://example.invalid', self.research)
                    self.assertEqual(run.call_count, 0 if same else 1)
            finally:
                os.chdir(original_cwd)

    def test_published_projection_readback_preserves_production(self):
        self._publish()
        with self.assertRaisesRegex(RuntimeError, 'RESEARCH_PRODUCTION_CHANGED'):
            self._publish(mutated=True)

    def test_identical_projection_does_not_post(self):
        self._publish(same=True)



if __name__ == "__main__":
    unittest.main()




class DelayedRecoveryRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.day = "2026-10-17"
        (self.state / "daily-runtime" / self.day).mkdir(parents=True)
        (self.state / "daily-runtime" / self.day / "authority.json").write_text("{}")
        self.metadata = self.state / "relay-state.json"
        self.metadata.write_text(json.dumps({"OPERATIONAL_DATE_JST": self.day, "MORNING_COMPLETE":False}))
    def route(self, time="08:00:00", phase="predeadline"):
        return bootstrap.recovery_route(self.state, self.day, phase, _rescue_datetime.fromisoformat(self.day + "T" + time + "+09:00"))
    def test_normal_0215_and_before_eight_stay_normal(self):
        for time in ("02:15:00", "07:59:59"):
            self.assertEqual(self.route(time, "morning")["phase"], "morning")
    def test_after_eight_missing_morning_uses_isolated_lane(self):
        self.assertEqual(self.route()["phase"], "same-day-rescue")
    def test_success_never_runs_rescue(self):
        self.metadata.write_text(json.dumps({"OPERATIONAL_DATE_JST":self.day,"MORNING_COMPLETE":True}))
        self.assertEqual(self.route()["phase"], "predeadline")
    def test_existing_partial_locks_are_not_overwritten(self):
        p=self.state / "store/snapshots/morning/prediction-race.json";p.parent.mkdir(parents=True);p.write_text("locked")
        self.assertEqual(self.route()["recovery_route"], "PARTIAL_CANONICAL_LOCK_REQUIRES_REVIEW")
        self.assertEqual(p.read_text(), "locked")
    def test_saved_recovery_is_not_regenerated(self):
        p=self.state / "rescue/feed.json";p.parent.mkdir();p.write_text("saved")
        self.assertEqual(self.route()["recovery_route"], "ALREADY_SAVED_NO_REGENERATION")
    def test_retry_budget_is_bounded(self):
        p=self.state / "recovery-failures" / self.day;p.mkdir(parents=True)
        (p / "1.json").write_text("{}");self.assertEqual(self.route()["phase"], "same-day-rescue")
        (p / "2.json").write_text("{}");self.assertEqual(self.route()["recovery_route"], "BOUNDED_ATTEMPTS_EXHAUSTED")
    def test_night_and_past_dates_are_unchanged(self):
        self.assertEqual(self.route(phase="night")["phase"], "night")
        self.assertEqual(bootstrap.recovery_route(self.state, "2026-10-16", "predeadline", _rescue_datetime.fromisoformat("2026-10-17T09:00:00+09:00"))["phase"], "predeadline")
    def test_missing_authority_never_attempts_recovery(self):
        (self.state / "daily-runtime" / self.day / "authority.json").unlink()
        self.assertEqual(self.route()["recovery_route"], "NO_SAVED_DAY_AUTHORITY")


class SavedRescueCronContinuationTests(DelayedRecoveryRoutingTests):
    def setUp(self):
        super().setUp()
        self.day = "2026-10-18"
        self.metadata.write_text(json.dumps({"OPERATIONAL_DATE_JST":self.day,"MORNING_COMPLETE":False}))
        (self.state / "daily-runtime" / self.day).mkdir(parents=True)
        (self.state / "daily-runtime" / self.day / "authority.json").write_text("{}")

    def saved_feed(self):
        p = self.state / "rescue/feed.json"
        p.parent.mkdir(exist_ok=True)
        p.write_text("immutable saved predictions")
        return p

    def test_delayed_morning_and_auto_continue_only_verified_saved_state(self):
        self.saved_feed()
        before = {str(p):p.read_bytes() for p in self.state.rglob("*") if p.is_file()}
        for phase in ("morning", "auto"):
            with self.subTest(phase=phase), patch("daily_predeadline_authority_recovery_v1.certificate") as verify:
                value = self.route("08:44:49", phase)
                self.assertEqual(value["phase"], "predeadline")
                self.assertEqual(value["recovery_route"], "SAVED_RESCUE_PREDEADLINE_CONTINUATION")
                verify.assert_called_once_with(self.state,self.day,now=_rescue_datetime.fromisoformat(self.day+"T08:44:49+09:00"))
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.state.rglob("*") if p.is_file()})

    def test_missing_or_invalid_certificate_never_resumes(self):
        self.saved_feed()
        for phase in ("morning", "auto"):
            with self.subTest(phase=phase), self.assertRaisesRegex(RuntimeError,"BOUNDARY_MISSING"):
                self.route("08:44:49", phase)
        with patch("daily_predeadline_authority_recovery_v1.certificate",side_effect=RuntimeError("ADMITTED_OCT18_BOUNDARY")):
            with self.assertRaisesRegex(RuntimeError,"ADMITTED_OCT18_BOUNDARY"):
                self.route("08:44:49", "morning")

    def test_normal_morning_live_night_and_completed_morning_keep_their_phase(self):
        self.saved_feed()
        with patch("daily_predeadline_authority_recovery_v1.certificate") as verify:
            for time,phase in (("02:15:00","morning"),("07:59:59","morning"),("09:00:00","predeadline"),("23:15:00","night")):
                self.assertEqual(self.route(time,phase)["phase"],phase)
            self.metadata.write_text(json.dumps({"OPERATIONAL_DATE_JST":self.day,"MORNING_COMPLETE":True}))
            self.assertEqual(self.route("09:00:00","morning")["phase"],"morning")
            verify.assert_not_called()

    def test_other_days_are_not_admitted_by_the_new_route(self):
        self.saved_feed()
        for day in ("2026-10-17","2026-10-19"):
            self.day = day
            self.metadata.write_text(json.dumps({"OPERATIONAL_DATE_JST":day,"MORNING_COMPLETE":False}))
            self.assertEqual(self.route("08:44:49","morning")["phase"],"morning")


class DelayedRecoverySourceSelectionTests(unittest.TestCase):
    """Select an already frozen runtime; never create predictions or live state."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fixture = Scenario(self.root / "source-fixture")

    def state_for(self, day="2026-10-19"):
        state = self.root / day
        shutil.copytree(self.fixture.store / "g11", state / "store/g11")
        authority = d.create(
            state, day, self.fixture.main, "b" * 40,
            now=_rescue_datetime.fromisoformat(day + "T02:15:00+09:00"),
        )
        return state, authority

    def prepare(self, state, day, now_day=None):
        current = _rescue_datetime.fromisoformat((now_day or day) + "T08:10:00+09:00")
        class FixedClock(_rescue_datetime):
            @classmethod
            def now(cls, tz=None):
                return current.astimezone(tz)
        with patch.object(bootstrap, "datetime", FixedClock):
            return bootstrap.prepare(state, day, "same-day-rescue", self.root / "unused-source")

    def test_new_day_reuses_verified_frozen_source_without_state_mutation(self):
        day = "2026-10-19"
        state, authority = self.state_for(day)
        before = {p.relative_to(state).as_posix(): p.read_bytes()
                  for p in state.rglob("*") if p.is_file()}
        selected = self.prepare(state, day)
        self.assertEqual(selected["source_sha"], authority["runtime_source_sha"])
        self.assertEqual(selected["frozen"], "true")
        self.assertEqual(before, {p.relative_to(state).as_posix(): p.read_bytes()
                                 for p in state.rglob("*") if p.is_file()})
        self.assertFalse((state / "rescue").exists())

    def test_existing_saved_boundary_source_is_retained(self):
        state, _ = self.state_for()
        boundary = state / "rescue/boundary.json"
        boundary.parent.mkdir()
        # Only selection is tested here; the existing private boundary verifier
        # still owns full certificate verification before any recovery.
        boundary.write_text(json.dumps({"runtime_source_sha": "c" * 40}))
        before = boundary.read_bytes()
        self.assertEqual(self.prepare(state, "2026-10-19")["source_sha"], "c" * 40)
        self.assertEqual(boundary.read_bytes(), before)

    def test_existing_incident_source_exceptions_are_unchanged(self):
        for day, expected in (
            ("2026-10-16", "e508a0be5267349beb0d1bda425de9d828671d47"),
            ("2026-10-18", "122a785806395b43145a0189c5f6724d5e8e8d4a"),
        ):
            with self.subTest(day=day):
                state, _ = self.state_for(day)
                self.assertEqual(self.prepare(state, day)["source_sha"], expected)

    def test_past_day_cannot_start_new_rescue(self):
        state, _ = self.state_for("2026-10-18")
        with self.assertRaisesRegex(RuntimeError, "RESCUE_CURRENT_DAY_ONLY"):
            self.prepare(state, "2026-10-18", now_day="2026-10-19")

    def test_tampered_authority_cannot_select_any_runtime(self):
        state, _ = self.state_for()
        path = state / "daily-runtime/2026-10-19/authority.json"
        value = json.loads(path.read_bytes())
        value["runtime_source_sha"] = "c" * 40
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_SHA_MISMATCH"):
            self.prepare(state, "2026-10-19")

    def test_tampered_archive_cannot_select_any_runtime(self):
        state, authority = self.state_for()
        archive = state / "daily-runtime/2026-10-19" / authority["source_archive"]
        archive.write_bytes(b"invalid archive")
        with self.assertRaisesRegex(RuntimeError, "DAILY_SOURCE_ARCHIVE_SHA_MISMATCH"):
            self.prepare(state, "2026-10-19")

    def test_missing_authority_never_falls_back_to_an_old_runtime(self):
        with self.assertRaisesRegex(RuntimeError, "DAILY_AUTHORITY_UNKNOWN"):
            self.prepare(self.root / "missing", "2026-10-19")


class FirstLiveReadbackEvidenceTests(unittest.TestCase):
    """Synthetic saved LOCKs and exact response bytes; no acquisition or models."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.day = "2026-12-03"
        self.race = "20261203-01-01"
        self.authority = {
            "operational_date_jst": self.day, "authority_sha256": "a" * 64,
            "runtime_source_sha": "b" * 40, "immutable": True,
            "p3": {}, "abeken_v53": {}, "wild": {}, "true_ai": {},
        }
        live = {"status": "READY", "snapshot_sha256": "c" * 64,
                "captured_at_jst": self.day + "T09:54:00+09:00",
                "practical_bets": ["1-2-3"], "production_points": 1}
        v53 = {"snapshot_sha256": "d" * 64,
               "captured_at_jst": self.day + "T09:54:00+09:00",
               "locked_at_jst": self.day + "T09:54:01+09:00",
               "practical_bets": ["1-3-2"]}
        self.feed = {
            "operational_date_jst": self.day, "stage": "PREDEADLINE",
            "status": "PASS", "source": {"github_sha": "b" * 40},
            "daily_runtime": d.feed_binding(self.authority, "PREDEADLINE"),
            "races": [{"key": self.race, "formal_status": "FORMAL",
                       "deadline_jst": self.day + "T10:00:00+09:00",
                       "predeadline": live,
                       "abeken_shadow": {"v53": {"formal_use": True,
                                                "live": v53}}}],
        }
        self.first_at = delivery.datetime.fromisoformat(
            self.day + "T09:54:30+09:00")
        self.root = d.day_root(self.state, self.day)
        self.root.mkdir(parents=True)
        (self.root / "authority.json").write_bytes(d.canonical(self.authority))
        self.saved_lock = self.state / "store/snapshots/predeadline/synthetic.json"
        self.saved_lock.parent.mkdir(parents=True)
        self.saved_lock.write_bytes(b'{"synthetic_saved_lock":true}\n')

    def saved_receipt(self, readback, payload="e" * 64):
        raw = hot.compact(readback)
        receipt = {
            "schema": "G11_DAILY_SITE_DELIVERY_RECEIPT_V1",
            "operational_date_jst": self.day, "phase": "PREDEADLINE",
            "authority_sha256": self.authority["authority_sha256"],
            "runtime_source_sha": self.authority["runtime_source_sha"],
            "site_payload_sha256": payload, "site_get_sha256": hot.hash_bytes(raw),
            "http_success": True, "site_get_readback": "PASS",
        }
        receipt["receipt_sha256"] = d.digest(d.canonical(receipt))
        path = self.root / "delivery/PREDEADLINE" / (payload + ".json")
        d.immutable(path, d.canonical(receipt) + b"\n")
        return receipt, raw, path

    def observe(self, *, at=None, readback=None, payload="e" * 64):
        receipt, raw, path = self.saved_receipt(
            self.feed if readback is None else readback, payload)
        result = delivery.remember_first_live_readback(
            self.state, self.feed, raw, self.authority, receipt, d,
            self.first_at if at is None else at)
        return result, path

    def evidence_bytes(self):
        return {path: path.read_bytes()
                for path in (self.root / "delivery-first-readback").rglob("*.json")}

    def test_first_observation_and_later_payload_keep_original_engine_times(self):
        saved_lock = self.saved_lock.read_bytes()
        first, parent = self.observe()
        before, parent_bytes = self.evidence_bytes(), parent.read_bytes()
        self.assertEqual({row["engine"] for row in first}, {"P3", "V53"})
        p3 = next(row for row in first if row["engine"] == "P3")
        v53 = next(row for row in first if row["engine"] == "V53")
        self.assertIsNone(p3["locked_at_jst"])
        self.assertEqual(p3["lock_time_evidence"], "NOT_AVAILABLE_IN_PUBLIC_LOCK")
        self.assertEqual(v53["locked_at_jst"], self.day + "T09:54:01+09:00")
        self.assertTrue(all(row["before_deadline_readback_proved"] for row in first))
        second, _ = self.observe(
            at=delivery.datetime.fromisoformat(self.day + "T10:02:00+09:00"),
            payload="f" * 64)
        self.assertEqual(second, first)
        self.assertEqual(self.evidence_bytes(), before)
        self.assertEqual(parent.read_bytes(), parent_bytes)
        self.assertEqual(self.saved_lock.read_bytes(), saved_lock)


    def test_engine_qualification_is_independent_for_p3_and_v53(self):
        self.feed["races"][0]["formal_status"] = "EXCLUDED"
        records, _ = self.observe()
        self.assertEqual([row["engine"] for row in records], ["V53"])
        self.assertEqual({path.parent.name for path in self.evidence_bytes()}, {"V53"})
        self.feed["races"][0]["formal_status"] = "FORMAL"
        self.feed["races"][0]["abeken_shadow"]["v53"]["formal_use"] = False
        records, _ = self.observe(payload="f" * 64)
        self.assertEqual([row["engine"] for row in records], ["P3"])
        self.assertEqual({path.parent.name for path in self.evidence_bytes()}, {"P3", "V53"})

    def test_late_first_observation_only_leaves_timeliness_unproved(self):
        records, _ = self.observe(at=delivery.datetime.fromisoformat(
            self.day + "T10:01:00+09:00"))
        self.assertTrue(records)
        for row in records:
            self.assertFalse(row["before_deadline_readback_proved"])
            self.assertFalse(row["device_arrival_observed"])
            self.assertTrue(row["readback_time_is_publication_upper_bound"])
            self.assertEqual(row["observation"], "FIRST_RECORDED_VERIFIED_SERVER_GET")
            self.assertNotIn("first_publication_at_jst", row)
            self.assertNotIn("late_publication_proved", row)

    def test_distinct_saved_snapshot_gets_its_own_record(self):
        self.observe()
        original = self.evidence_bytes()
        self.feed["races"][0]["predeadline"]["snapshot_sha256"] = "1" * 64
        records, _ = self.observe(payload="2" * 64)
        self.assertEqual(len(self.evidence_bytes()), 3)
        self.assertEqual(next(row for row in records if row["engine"] == "P3")[
            "lock_snapshot_sha256"], "1" * 64)
        self.assertTrue(all(path.read_bytes() == raw for path, raw in original.items()))

    def test_unmatched_snapshot_or_ticket_cannot_claim_either_engine(self):
        changed = copy.deepcopy(self.feed)
        changed["races"][0]["predeadline"]["snapshot_sha256"] = "1" * 64
        changed["races"][0]["abeken_shadow"]["v53"]["live"]["practical_bets"] = ["6-5-4"]
        records, _ = self.observe(readback=changed)
        self.assertEqual(records, [])
        self.assertEqual(self.evidence_bytes(), {})

    def test_body_hash_and_foreign_authority_reject_without_sidecars(self):
        receipt, raw, _ = self.saved_receipt(self.feed)
        with self.assertRaisesRegex(RuntimeError, "FIRST_READBACK_BODY_HASH"):
            delivery.remember_first_live_readback(
                self.state, self.feed, raw + b" ", self.authority,
                receipt, d, self.first_at)
        changed = copy.deepcopy(self.feed)
        changed["daily_runtime"]["authority_sha256"] = "0" * 64
        receipt, raw, _ = self.saved_receipt(changed, "f" * 64)
        with self.assertRaisesRegex(RuntimeError, "DAILY_SITE_AUTHORITY_MISMATCH"):
            delivery.remember_first_live_readback(
                self.state, self.feed, raw, self.authority,
                receipt, d, self.first_at)
        self.assertEqual(self.evidence_bytes(), {})

    def test_existing_tampered_sidecar_is_held_without_replacement(self):
        self.observe()
        path = next(path for path in self.evidence_bytes() if path.parent.name == "P3")
        value = json.loads(path.read_bytes())
        value["first_recorded_readback_at_jst"] = self.day + "T09:53:00+09:00"
        path.write_bytes(d.canonical(value))
        before = self.evidence_bytes()
        with self.assertRaisesRegex(RuntimeError, "FIRST_READBACK_SAVED_BINDING"):
            self.observe(payload="f" * 64)
        self.assertEqual(self.evidence_bytes(), before)

    def test_retry_reverifies_original_parent_even_with_a_valid_new_receipt(self):
        _, parent = self.observe()
        before = self.evidence_bytes()
        value = json.loads(parent.read_bytes())
        value["http_success"] = False
        parent.write_bytes(d.canonical(value))
        corrupted = parent.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "FIRST_READBACK_RECEIPT_BINDING"):
            self.observe(payload="f" * 64)
        self.assertEqual(self.evidence_bytes(), before)
        self.assertEqual(parent.read_bytes(), corrupted)

    def test_receipts_join_complete_compact_inventory_without_changing_locks(self):
        import encrypt_runtime_state_v1 as checkpoint
        relay = {
            "OPERATIONAL_DATE_JST": self.day, "MORNING_COMPLETE": True,
            "CRITICAL": {
                "SCHEMA": "G11_PREDEADLINE_CRITICAL_CHECKPOINT_V1",
                "CRITICAL_CHECKPOINT_STATUS": "PASS",
                "OPERATIONAL_DATE": self.day, "LAST_CRITICAL_RUN_ID": "101",
                "POST_DEADLINE_GENERATION": 0, "LAST_TIMELY_SOURCE_COUNT": 1,
                "AUTHORITY_SHA256": self.authority["authority_sha256"],
                "RUNTIME_SOURCE_SHA": self.authority["runtime_source_sha"],
            },
        }
        (self.state / "relay-state.json").write_bytes(d.canonical(relay))
        before = checkpoint.snapshot_state(self.state)
        locks = d.lock_inventory(self.state / "store", self.day, "PREDEADLINE")
        self.observe()
        manifest = checkpoint.delta_manifest(
            self.state, before, "g11-state-v4-published-" + self.day + "-100",
            "9" * 64)
        paths = {path.relative_to(self.state).as_posix() for path in self.evidence_bytes()}
        self.assertEqual(len(paths), 2)
        self.assertTrue(paths <= set(manifest["changed"]))
        self.assertTrue(paths <= set(manifest["target"]["files"]))
        self.assertEqual(d.lock_inventory(
            self.state / "store", self.day, "PREDEADLINE"), locks)
        for name in locks:
            self.assertEqual(before["files"]["store/" + name],
                             manifest["target"]["files"]["store/" + name])
