from datetime import date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from live_position_delivery_v1 import JST, open_exhibitions, packet_dir, score


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name)
        self.day = '2026-12-05'
        self.key = '20261205-01-03'
        self.clock = datetime(2026, 12, 5, 14, 20, tzinfo=JST)
        self.task = {'KIND': 'BEFOREINFO', 'SOURCE_ID': 'beforeinfo-' + self.key, 'RACE_KEY': self.key,
                     'DUE_AT_JST': (self.clock + timedelta(minutes=1)).isoformat(),
                     'MUST_FINISH_BEFORE_JST': (self.clock + timedelta(minutes=8)).isoformat()}
        self.live = self.store / 'snapshots/predeadline'
        self.live.mkdir(parents=True)

    def due(self, now=None, eligible=True):
        return open_exhibitions(self.store, self.day, [self.task], {self.key} if eligible else set(), now or self.clock)

    def test_open_exhibition_not_market_and_never_regenerate(self):
        (self.live / ('odds3t-' + self.key + '.json')).touch()
        self.assertEqual(self.due(), set())
        (self.live / ('published-exhibition-' + self.key + '.json')).touch()
        self.assertEqual(self.due(), {self.key})
        self.assertFalse(self.due(eligible=False))
        self.assertFalse(self.due(self.clock + timedelta(minutes=8)))
        self.assertFalse(self.due(self.clock - timedelta(minutes=3)))
        self.assertFalse(self.due(self.clock + timedelta(days=1)))
        saved = packet_dir(self.store, self.day)
        saved.mkdir(parents=True)
        (saved / ('collection-packet-' + self.key + '.json')).touch()
        self.assertFalse(self.due())

    def test_delivery_runs_after_primary_sends_and_before_fresh_checkpoint(self):
        text = (Path(__file__).resolve().parents[1] / '.github/workflows/g11-free-runner.yml').read_text()
        steps = ['critical-publish', 'warm-publish', 'wild-position-due', 'wild-position-runtime',
                 'wild-position', 'encrypt-state', 'critical-retry']
        order = [text.index('id: ' + step + '\n') for step in steps]
        self.assertEqual(order, sorted(order))
        self.assertIn("G11_POSITION_PUBLICATION: ${{steps.wild-position.outputs.changed=='true'}}", text)
        self.assertIn("&&steps.wild-position.outcome=='skipped'", text)

    def test_native_collector_only_reads_exhibition_and_suppresses_late_or_withdrawn(self):
        try:
            from g11.canonical import official_pipeline as official
            from g11.wild_pack.v1 import runtime_orchestrator_v1 as wild
        except ModuleNotFoundError as exc:
            if exc.name == 'g11':
                self.skipTest('native runtime is installed in frozen integration runs')
            raise
        class Clock(datetime):
            instant = self.clock

            @classmethod
            def now(cls, tz=None):
                return cls.instant.astimezone(tz)

        next_race = self.key[:-1] + '4'
        second = dict(self.task, SOURCE_ID='beforeinfo-' + next_race, RACE_KEY=next_race)
        info = {'PREDEADLINE_PLAN': [self.task, second]}
        for task in info['PREDEADLINE_PLAN']:
            (self.live / (task['SOURCE_ID'] + '.json')).touch()
        def read(store, stage, name):
            if stage == 'morning':
                self.assertEqual(name, 'official-day-input')
                payload = info
            else:
                self.assertTrue(name.startswith('beforeinfo-'))
                payload = {'RACE_KEY': name[11:], 'KIND': 'BEFOREINFO', 'STATUS': 'PREDEADLINE_SOURCE_COMPLETE',
                           'CAPTURED_AT_JST': self.clock.isoformat(), 'PARSED': {'observed': True}}
            return {'SNAPSHOT': {'PAYLOAD': payload}, 'SNAPSHOT_SHA256': 'a' * 64}
        def features(*args):
            recs = [{'RACE_ID': key, 'FEATURE_ASOF_TIME': self.clock.isoformat(), 'MORNING_FEATURE_SNAPSHOT_SHA256': 'b'*64}
                    for key in (self.key, next_race)]
            return {'ARTIFACT_SHA256':'a'*64}, {'SCHEMA': 'G11_TRUE_AI_MORNING_FEATURE_BATCH_V1', 'RACE_COUNT': 2,
                                               'OPERATIONAL_DATE_JST': self.day, 'RECORDS': recs}
        def predict(*args):
            self.assertEqual(args[1], next_race)
            value = {wid: {'MODEL_VERSION': wid, 'CURRENT_ID': wid} for wid in wild.PRE_RACE_WILD_IDS}
            return dict(value, SELECTED={'HEAD': 1, 'SECOND': 2, 'THIRD': 3, 'PROBABILITY': 0.1},
                        FULL_PATH_COUNTS={'HEAD':6, 'SECOND':30, 'THIRD':120})
        morning = self.store / 'g11/wild-pack-oos/morning' / self.day
        morning.mkdir(parents=True)
        (morning / 'position-oos-admission.manifest.json').touch()
        with patch.object(wild, 'datetime', Clock), patch.object(official.OfficialArtifactStore, 'load_verified_snapshot', read), \
                patch.object(wild, '_load_manifest_artifact', features), patch.object(wild, '_pre_race_status', return_value={}), \
                patch.object(wild.predeadline_availability, 'load_verified', side_effect=lambda root, k: {} if k==self.key else None), \
                patch.object(wild.pre_position, 'predict_live', side_effect=predict):
            score(self.store, self.day, {self.key, next_race})
            path = packet_dir(self.store,self.day) / ('collection-packet-' + next_race + '.json')
            self.assertTrue(path.is_file())
            self.assertFalse(path.with_name('collection-packet-' + self.key + '.json').exists())
            self.assertEqual(json.loads(path.read_bytes())['SOURCES']['BEFOREINFO']['CAPTURED_AT_JST'], self.clock.isoformat())
            path.unlink()
            def slow(*args):
                Clock.instant = self.clock + timedelta(minutes=8)
                return predict(*args)
            with patch.object(wild.pre_position, 'predict_live', side_effect=slow):
                score(self.store, self.day, {next_race})
            self.assertFalse(path.exists())
