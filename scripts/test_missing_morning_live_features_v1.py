"""Exact retained feature functions; synthetic inputs and an explicit test clock.

No model inference or saved-state mutation is performed. Native feature and
contract bodies are loaded from the required external d82 checkout; none are
embedded here. Package containers avoid unrelated model imports in this pure
feature regression. The actual legacy filter and raw reader remain native.
"""
from __future__ import annotations

import ast
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import types
from typing import Any, Mapping, Sequence
import unittest
from unittest import mock

import daily_predeadline_authority_recovery_v1 as live
import missing_morning_rescue_v1 as missing


SOURCE_ROOT = os.environ.get('G11_SAVED_PROJECTION_SOURCE_ROOT')
MODULE_PATHS = {
    'head': 'g11/growth_p3/v1_1/true_ai_head_adoption_v1.py',
    'entry': 'g11/relay/rescue_entry_v2.py',
    'dataset': 'g11/true_ai/v1/src/true_ai_dataset_v1.py',
    'contract': 'g11/true_ai/v1/src/true_ai_contract_v1.py',
}
JST = timezone(timedelta(hours=9))
RACE = '20261205-21-08'


class FixtureClock(datetime):
    observed = datetime.fromisoformat('2026-12-05T12:01:00+09:00')

    @classmethod
    def now(cls, tz=None):
        return cls.observed if tz is None else cls.observed.astimezone(tz)


def native_module(root, key, namespace=None, *, selected=None, without_contract=False):
    path = root / MODULE_PATHS[key]
    module = types.ModuleType(MODULE_PATHS[key][:-3].replace('/', '.'))
    module.__file__ = str(path)
    if namespace:
        vars(module).update(namespace)
    tree = ast.parse(path.read_text(encoding='utf-8'))
    if selected is not None:
        tree.body = [node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in selected]
        if {node.name for node in tree.body} != set(selected):
            raise AssertionError('EXACT_NATIVE_FUNCTIONS_MISSING')
    if without_contract:
        tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom)
            and node.module == 'g11.true_ai.v1.src')]
    exec(compile(tree, str(path), 'exec'), vars(module))
    return module


@unittest.skipUnless(SOURCE_ROOT, 'requires exact retained source checkout')
class NativeLiveFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(SOURCE_ROOT).resolve()
        for name in MODULE_PATHS.values():
            self.assertTrue((self.root / name).is_file(), name)
        authority_path = Path(os.environ.get('G11_AUTHORITY_TEST_MODULE',
            str(self.root / 'g11/relay/daily_runtime_authority_v1.py')))
        authority_bytes = authority_path.read_bytes()
        self.assertEqual(hashlib.sha256(authority_bytes).hexdigest(),
            'd3721fa371d28fc502912f2281e2faefd25d6562c6828727e23541c8eb12fcbe')
        authority = types.ModuleType('_retained_native_feature_inventory')
        authority.__file__ = str(authority_path)
        exec(compile(authority_bytes, str(authority_path), 'exec'), vars(authority))
        self.native_inventory = authority.source_inventory(self.root)
        contract = native_module(self.root, 'contract')
        self.dataset = native_module(self.root, 'dataset', {'CONTRACT': contract},
            without_contract=True)
        self.native = self.dataset.build_morning_feature_batch
        self.entry = native_module(self.root, 'entry', {
            'copy': copy, 're': re, 'datetime': FixtureClock, 'JST': JST,
            'TRUE_AI_RESCUE_SAFETY_MARGIN': timedelta(minutes=2),
            '_ORIGINAL_TRUE_AI_BUILD': self.native, 'Any': Any, 'Mapping': Mapping,
        }, selected={'_future_only_true_ai_batch'})
        self.head = native_module(self.root, 'head', {
            'DATASET': self.dataset, 'CONTRACT': contract, 'deepcopy': copy.deepcopy,
            'datetime': datetime, 'Any': Any, 'Mapping': Mapping,
            'Sequence': Sequence, 're': re,
        }, selected={'TrueAIHeadAdoptionError', '_require', '_date_for_race', '_raw_record'})
        self.original = self.head._raw_record
        self.legacy = self.entry._future_only_true_ai_batch
        self.dataset.build_morning_feature_batch = self.legacy
        self.cert = {
            'bootstrap_mode': missing.MODE,
            'operational_date_jst': missing.INITIAL_DAY,
            'runtime_source_sha': missing.INITIAL_APPROVED_SOURCE_SHA,
            'source_files': self.native_inventory,
        }
        modules = {}
        for name in ('g11', 'g11.growth_p3', 'g11.growth_p3.v1_1', 'g11.relay',
                     'g11.true_ai', 'g11.true_ai.v1', 'g11.true_ai.v1.src'):
            modules[name] = types.ModuleType(name)
            modules[name].__path__ = []
        for module in (self.head, self.entry, self.dataset, contract):
            modules[module.__name__] = module
        for name, module in list(modules.items()):
            if '.' in name:
                parent, child = name.rsplit('.', 1)
                setattr(modules[parent], child, module)
        self.enterContext(mock.patch.dict(sys.modules, modules))
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        FixtureClock.observed = datetime.fromisoformat('2026-12-05T12:01:00+09:00')
        self.rows = []
        for boat in range(1, 7):
            values = {'日付': '2026-12-05', '場': '芦屋', '場コード': '21',
                '開催日次': 2, 'R': 8, '標準レースキー': RACE, '艇番': boat,
                '登録番号': 4000 + boat, '級別': 'A1', '支部': '福岡', 'F数': 0,
                'L数': 0, '締切': '12:02', '取得時刻': '2026-12-05T09:42:00+09:00',
                '初日フラグ': False, '女子戦フラグ': False,
                'fallback_used': 'NONE', '入力状態': 'COMPLETE'}
            self.rows.append([values.get(name) for name in self.dataset.RAW38_REQUIRED_FIELDS])

    def read(self, rows=None):
        return self.head._raw_record(RACE, self.rows if rows is None else rows, '1' * 64)

    def test_retained_authority_inventory_includes_all_native_dependency_files(self):
        for name in MODULE_PATHS.values():
            with self.subTest(path=name):
                self.assertEqual(self.native_inventory[name],
                    hashlib.sha256((self.root / name).read_bytes()).hexdigest())

    def test_actual_legacy_failure_and_native_live_features_unchanged(self):
        before = copy.deepcopy(self.rows)
        with self.assertRaisesRegex(self.head.TrueAIHeadAdoptionError, '^RAW_FEATURE_RACE$'):
            self.read()
        self.dataset.build_morning_feature_batch = self.native
        expected = self.read()
        self.dataset.build_morning_feature_batch = self.legacy
        with live._missing_morning_live_features(self.cert):
            self.assertEqual(self.read(), expected)
            self.assertIs(self.head._raw_record.__code__, self.original.__code__)
            self.assertIs(self.dataset.build_morning_feature_batch, self.legacy)
            filtered = self.legacy({'PAYLOAD': {'RAW38_FIELDS': list(self.dataset.RAW38_REQUIRED_FIELDS),
                'RAW38_ROWS': self.rows, 'OPERATIONAL_DATE_JST': '2026-12-05'}},
                morning_artifact_sha256='1' * 64)
            self.assertEqual(filtered['RECORDS'], [])
        self.assertEqual(self.rows, before)
        self.assertIs(self.head._raw_record, self.original)
        self.assertIs(self.dataset.build_morning_feature_batch, self.legacy)
        with self.assertRaisesRegex(self.head.TrueAIHeadAdoptionError, '^RAW_FEATURE_RACE$'):
            self.read()

    def test_more_than_two_minutes_retains_native_feature_identity(self):
        FixtureClock.observed = datetime.fromisoformat('2026-12-05T11:59:59+09:00')
        expected = self.read()
        with live._missing_morning_live_features(self.cert):
            self.assertEqual(self.read(), expected)

    def test_native_packet_identity_cardinality_and_time_guards_stay_active(self):
        bad_race = copy.deepcopy(self.rows)
        bad_race[0][self.dataset.RAW38_REQUIRED_FIELDS.index('標準レースキー')] = '20261205-21-09'
        late = copy.deepcopy(self.rows)
        index = self.dataset.RAW38_REQUIRED_FIELDS.index('取得時刻')
        for row in late:
            row[index] = '2026-12-05T12:03:00+09:00'
        with live._missing_morning_live_features(self.cert):
            for rows, error in ((self.rows[:5], 'RAW_PACKET_SIX'),
                                (bad_race, 'RAW_PACKET_RACE_BINDING'),
                                (late, 'RAW_FEATURE_RECONSTRUCTION')):
                with self.subTest(error=error), self.assertRaisesRegex(self.head.TrueAIHeadAdoptionError, error):
                    self.read(rows)

    def test_downstream_exception_restores_reader_and_global_filter(self):
        with self.assertRaisesRegex(RuntimeError, 'downstream failure'):
            with live._missing_morning_live_features(self.cert):
                self.read()
                raise RuntimeError('downstream failure')
        self.assertIs(self.head._raw_record, self.original)
        self.assertIs(self.dataset.build_morning_feature_batch, self.legacy)

    def test_wrong_source_or_day_fails_before_reader_replacement(self):
        for name, value in (('runtime_source_sha', '0' * 40),
                            ('operational_date_jst', '2026-12-06')):
            cert = {**self.cert, name: value}
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, 'LIVE_FEATURE_SCOPE'):
                with live._missing_morning_live_features(cert):
                    self.fail('unverified scope entered')
            self.assertIs(self.head._raw_record, self.original)

    def test_source_pin_and_unexpected_global_binding_fail_closed(self):
        cert = copy.deepcopy(self.cert)
        cert['source_files'][MODULE_PATHS['dataset']] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'LIVE_FEATURE_SOURCE'):
            with live._missing_morning_live_features(cert):
                self.fail('wrong source admitted')
        self.dataset.build_morning_feature_batch = self.native
        with self.assertRaisesRegex(RuntimeError, 'LIVE_FEATURE_BINDING'):
            with live._missing_morning_live_features(self.cert):
                self.fail('unexpected global binding admitted')
        self.assertIs(self.head._raw_record, self.original)

    def test_other_routes_keep_the_existing_legacy_behavior(self):
        with live._missing_morning_live_features({'bootstrap_mode': 'OTHER'}):
            self.assertIs(self.head._raw_record, self.original)
            self.assertIs(self.dataset.build_morning_feature_batch, self.legacy)
            with self.assertRaisesRegex(self.head.TrueAIHeadAdoptionError, '^RAW_FEATURE_RACE$'):
                self.read()


if __name__ == '__main__':
    unittest.main()
