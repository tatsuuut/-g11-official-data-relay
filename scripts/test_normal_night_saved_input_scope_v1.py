"""Exercise the normal NIGHT entrypoint and saved decoder admission offline.

The relay and decoder are boundary doubles; the entrypoint and saved-scope
selection are real. No prediction, acquisition or production state is used.
"""
from contextlib import contextmanager
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import rescue_night_result_parser_v1 as entry


class NormalNightSavedInputScopeTests(unittest.TestCase):
    def exercise(self, *, marked=True, fail=False):
        with TemporaryDirectory() as temporary:
            state = Path(temporary).resolve()
            marker = state / 'store/g11/exhibition-input-compat/2026-11-27/activation.json'
            if marked:
                marker.parent.mkdir(parents=True)
                marker.write_bytes(b'{"offline_fixture":true}\n')
            before = {p.relative_to(state).as_posix(): p.read_bytes()
                      for p in state.rglob('*') if p.is_file()}
            events = []
            argv = ['entry', '--relay', '--phase', 'night', '--operational-date',
                    '2026-11-27', '--state-root', str(state)]
            modules = {name: ModuleType(name) for name in (
                'g11', 'g11.relay', 'g11.relay.v1', 'g11.canonical',
                'g11.canonical.official_pipeline', 'saved_morning_publication_20261109',
                'exhibition_input_compatibility_v1')}
            modules['g11'].relay = modules['g11.relay']
            modules['g11'].canonical = modules['g11.canonical']
            modules['g11.relay'].v1 = modules['g11.relay.v1']
            modules['g11.canonical'].official_pipeline = modules['g11.canonical.official_pipeline']
            modules['saved_morning_publication_20261109'].run_if_saved = lambda args: False

            @contextmanager
            def official_scope():
                events.append('official-enter')
                try:
                    yield
                finally:
                    events.append('official-exit')

            @contextmanager
            def decoder(root, day, candidate, *, read_only=False):
                self.assertEqual(root, state)
                self.assertEqual(day, '2026-11-27')
                self.assertTrue(read_only)
                self.assertIn('official-enter', events)
                events.append('decoder-enter')
                try:
                    yield
                finally:
                    events.append('decoder-exit')

            @contextmanager
            def archive(official):
                self.assertIs(official, modules['g11.canonical.official_pipeline'])
                events.append('archive-enter')
                try:
                    yield
                finally:
                    events.append('archive-exit')

            def relay(arguments):
                self.assertEqual(arguments, argv[2:])
                expected = ['official-enter'] + (['decoder-enter'] if marked else []) + ['archive-enter']
                self.assertEqual(events, expected)
                events.append('relay')
                if fail:
                    raise ValueError('injected saved-reader failure')
                return 'NIGHT_BOUNDARY_COMPLETED'

            modules['g11.relay.v1'].main = relay
            modules['exhibition_input_compatibility_v1'].context = decoder
            with patch.dict(sys.modules, modules), patch.object(sys, 'argv', argv[:]), \
                    patch.object(entry, 'official_input_compatibility', official_scope), \
                    patch('night_archive_continuity_v1.isolated_night_archive', archive), \
                    patch.object(socket.socket, 'connect', side_effect=AssertionError('network prohibited')):
                if fail:
                    with self.assertRaisesRegex(ValueError, 'injected saved-reader failure'):
                        entry.run_relay()
                else:
                    self.assertEqual(entry.run_relay(), 'NIGHT_BOUNDARY_COMPLETED')
                self.assertEqual(sys.argv, argv)
            expected = ['official-enter'] + (['decoder-enter'] if marked else [])
            expected += ['archive-enter', 'relay', 'archive-exit']
            expected += (['decoder-exit'] if marked else []) + ['official-exit']
            self.assertEqual(events, expected)
            after = {p.relative_to(state).as_posix(): p.read_bytes()
                     for p in state.rglob('*') if p.is_file()}
            self.assertEqual(after, before)

    def test_activated_decoder_wraps_normal_night_before_archive_and_relay(self):
        self.exercise()

    def test_reader_failure_restores_decoder_archive_and_argv(self):
        self.exercise(fail=True)

    def test_missing_activation_keeps_native_reader_without_new_activation(self):
        self.exercise(marked=False)


class BoundPublisherPacketTests(unittest.TestCase):
    """Synthetic receipt identities only. A layout may be the same race's national beforeinfo."""
    def setUp(self):
        from saved_alternate_archive_v1 import bound_inputs
        self.key = '20261203-19-02'
        clock = '2026-12-03T13:56:00+09:00'
        self.odds = {'SOURCE_ID': 'fixture-market', 'CAPTURED_AT_JST': clock}
        self.layout = {'SOURCE_ID': 'beforeinfo-' + self.key, 'CAPTURED_AT_JST': clock}
        exhibition = {'SOURCE_ID': 'boatcast-preview-fixture', 'CAPTURED_AT_JST': clock.replace('+', '.000000+')}
        self.parents = [exhibition, self.layout, self.odds]
        day = {'OPERATIONAL_DATE_JST':'2026-12-03', 'PREDEADLINE_PLAN':[
            {'RACE_KEY':self.key, 'MUST_FINISH_BEFORE_JST':'2026-12-03T14:00:00+09:00'}]}
        morning = {'SNAPSHOT_SHA256':'m', 'SNAPSHOT':{'PAYLOAD':day}}
        before = {'SNAPSHOT_SHA256':'b', 'SNAPSHOT':{'NAME':'published-exhibition-' + self.key,
            'SOURCE_RECEIPTS':[exhibition, self.layout], 'PAYLOAD':{
                'CAPTURED_AT_JST':clock, 'LAYOUT_SOURCE_ID':self.layout['SOURCE_ID']}}}
        market = {'SNAPSHOT_SHA256':'o', 'SNAPSHOT':{'SOURCE_RECEIPTS':[self.odds]}}
        def require(ok, msg):
            if not ok:
                raise ValueError(msg)
        official = SimpleNamespace(_require=require,
            CanonicalRunner=SimpleNamespace(_combined_receipts=lambda *args:list(self.parents)),
            VENUE_MARKET=SimpleNamespace(recheck=lambda *args:market, source_matches=lambda r,k:r==self.odds),
            PUBLISHED_PREVIEW=SimpleNamespace(load_beforeinfo=lambda *args:before, race_roster=lambda *args:{}))
        store = SimpleNamespace(load_verified_snapshot=lambda *args:morning)
        self.payload = {'MORNING_INPUT_SNAPSHOT_SHA256':'m', 'BEFOREINFO_SNAPSHOT_SHA256':'b',
                        'ODDS_SNAPSHOT_SHA256':'o'}
        self.decode = lambda rows:bound_inputs(official, store, self.key, self.payload, rows, [], [self.layout])

    def test_exhibition_completion_receipt_is_not_national_layout(self):
        from saved_alternate_archive_v1 import has_preview_packet
        self.assertTrue(has_preview_packet(self.parents))
        _, selected, proof = self.decode(self.parents)
        self.assertEqual(selected, self.parents[:1])
        self.assertEqual(proof['BEFOREINFO_SOURCE_IDS'], [r['SOURCE_ID'] for r in self.parents[:2]])
        self.assertEqual(proof['MARKET_SOURCE_ID'], self.odds['SOURCE_ID'])

    def test_missing_parent_rejected(self):
        with self.assertRaisesRegex(ValueError, 'SAVED_PUBLISHER_RECEIPT_BINDING'):
            self.decode(self.parents[1:])

    def test_same_race_other_market_snapshot_rejected(self):
        self.payload['ODDS_SNAPSHOT_SHA256'] = 'other'
        with self.assertRaisesRegex(ValueError, 'SAVED_PUBLISHER_ODDS_SHA'):
            self.decode(self.parents)


if __name__ == '__main__':
    unittest.main()
