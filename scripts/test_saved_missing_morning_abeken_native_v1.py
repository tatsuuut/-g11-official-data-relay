"""Native saved ABEKEN display and absent formal-authority regressions.

Only synthetic saved documents are written. Exact external private source is
hash checked, then its unchanged reader/validator bodies run without producers.
Full checkpoint/parent admission is covered by the separate authenticated audit.
"""
import ast
import builtins
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import types
from typing import Any, Mapping, Sequence
import unittest
from unittest.mock import patch

import saved_missing_morning_projection_v1 as saved
from test_saved_missing_morning_projection_v1 import (
    native_abeken_fixture, retained_schedule_module,
)
from test_missing_morning_parent_fixture import AUTHORITY_SHA256, canonical

OFFICIAL = os.environ.get('G11_OFFICIAL_TEST_MODULE', '')
ROOT = os.environ.get('G11_SAVED_PROJECTION_SOURCE_ROOT', '')
SOURCE_HASHES = {
    'g11/abeken/v1/abeken_shadow_v1.py': '34b4d2f9bf16117e2a1129da073f44f874f784d80a7c326152e1130e4f7daaf9',
    'g11/abeken/v53/abeken_shadow_v53_runtime.py': '795e554dee650954037b185a6e905ac1df434c4f319ce8ba014fd45106c3e29f',
    'g11/canonical/public_app_feed.py': 'a8afe4d54fc586cb0bfcb178f5851239740ffa483a612587f2d1faa1edebba62',
    'g11/relay/daily_runtime_authority_v1.py': AUTHORITY_SHA256,
    'g11/relay/delayed_morning_recovery_v1.py': 'd90df97f1287ebf65db5950ddb7cd0e2234b3597b2d5fdb33b2871bc6c1ebf15',
}


def _source(root, relative):
    overrides = {
        'g11/relay/daily_runtime_authority_v1.py': 'G11_AUTHORITY_TEST_MODULE',
        'g11/relay/delayed_morning_recovery_v1.py': 'G11_RESCUE_TEST_MODULE',
    }
    path = Path(os.environ.get(overrides.get(relative, ''), '') or root / relative)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_HASHES[relative]:
        raise AssertionError('EXACT_NATIVE_ABEKEN_SOURCE_REQUIRED:' + relative)
    return path, raw


def _selected(raw, path, functions=(), classes=(), constants=()):
    nodes = []
    for node in ast.parse(raw, filename=str(path)).body:
        if isinstance(node, ast.ImportFrom) and node.module == '__future__':
            nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in functions:
            nodes.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in classes:
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id in constants for target in node.targets):
            nodes.append(node)
    return compile(ast.fix_missing_locations(ast.Module(nodes, [])), str(path), 'exec')


@contextmanager
def native_modules():
    """Expose actual native code temporarily; no permanent import substitution."""
    root = Path(ROOT or Path(OFFICIAL).parents[2])
    packages = ('g11', 'g11.abeken', 'g11.abeken.v1', 'g11.abeken.v53',
                'g11.canonical', 'g11.relay')
    modules = {name: types.ModuleType(name) for name in packages}
    for module in modules.values():
        module.__path__ = []
    official = retained_schedule_module()
    official.__dict__.update(stat=stat, os=os)
    raw = Path(OFFICIAL).read_bytes()
    extra_functions = {'_regular_file', '_safe_directory', '_load_json', '_json_bytes',
                       '_fsync_directory', '_write_exclusive'}
    code = _selected(raw, OFFICIAL, functions=extra_functions,
        constants={'SNAPSHOT_SCHEMA', 'VERIFIED_SNAPSHOT_SCHEMA'})
    exec(code, official.__dict__)
    original_class = next(node for node in ast.parse(raw).body
                          if isinstance(node, ast.ClassDef) and node.name == 'OfficialArtifactStore')
    methods = {'__init__', 'response_receipt', 'response_bytes', 'commit_snapshot',
               'load_snapshot', 'load_verified_snapshot'}
    original_class.body = [node for node in original_class.body
        if isinstance(node, ast.FunctionDef) and node.name in methods]
    future = ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)
    exec(compile(ast.fix_missing_locations(ast.Module([future, original_class], [])),
                 str(OFFICIAL), 'exec'), official.__dict__)
    modules['g11.canonical.official_pipeline'] = official
    for relative in SOURCE_HASHES:
        name = relative.removesuffix('.py').replace('/', '.')
        module = types.ModuleType(name)
        path, raw = _source(root, relative)
        module.__file__ = str(path)
        module.__dict__.update(json=json, Path=Path, datetime=datetime, timezone=timezone,
            timedelta=timedelta, Any=Any, Mapping=Mapping, Sequence=Sequence,
            dataclass=dataclass, re=__import__('re'))
        modules[name] = module
    for name, module in modules.items():
        if '.' in name:
            parent, leaf = name.rsplit('.', 1)
            setattr(modules[parent], leaf, module)
    with patch.dict(sys.modules, modules):
        for relative in SOURCE_HASHES:
            name = relative.removesuffix('.py').replace('/', '.')
            module = modules[name]
            path, raw = _source(root, relative)
            if relative.endswith('abeken_shadow_v53_runtime.py'):
                code = _selected(raw, path,
                    functions={'_boat', '_boats', 'form_buy_set', 'validate_decision', '_restore_json_graph'},
                    classes={'V53ContractError', 'ConditionalRoute'},
                    constants={'RUNTIME_LOGIC_VERSION', 'RUNTIME_DISPLAY_VERSION', 'RUNTIME_STATUS',
                               'RESEARCH_PROGRESS_PERCENT', 'SECOND_STATES', 'THIRD_STATES'})
            elif relative.endswith('public_app_feed.py'):
                code = _selected(raw, path, functions={'_require', '_abeken_public_projection'},
                    classes={'FeedError'}, constants={'JST', 'ABEKEN_STATUS_CAPABILITY', 'ABEKEN_RACE_SCHEMA'})
            else:
                code = compile(raw, str(path), 'exec')
            exec(code, module.__dict__)
        yield types.SimpleNamespace(
            official=official, legacy=modules['g11.abeken.v1.abeken_shadow_v1'],
            v53=modules['g11.abeken.v53.abeken_shadow_v53_runtime'],
            feed=modules['g11.canonical.public_app_feed'],
            daily=modules['g11.relay.daily_runtime_authority_v1'],
            rescue=modules['g11.relay.delayed_morning_recovery_v1'])


@unittest.skipUnless(OFFICIAL, 'exact external native source required')
class NativeAbekenBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = self.root / 'rescue/store'; self.store.mkdir(parents=True)
        self.native = self.enterContext(native_modules())
        self.keys = [f'20261205-19-{race:02d}' for race in range(1, 13) if race != 2]
        self.fixture = native_abeken_fixture(self.native.official, self.native.legacy,
            self.native.v53, self.store, self.keys)
        self.cert = self.fixture['certificate']
        self.original = self.native.feed._abeken_public_projection
        self.reader = saved._nonformal_abeken_projection(self.original, self.store, self.cert)

    def call(self):
        with saved._read_only():
            return self.reader(self.store.parent, 'MORNING', saved.DAY, set(self.keys))

    def alter_snapshot(self, transform):
        path = self.store / 'snapshots/morning' / ('abeken-v53-shadow-morning-' + self.keys[0] + '.json')
        value = json.loads(path.read_bytes())
        transform(value['PAYLOAD'])
        path.write_bytes(canonical(value) + b'\n')

    def test_native_missing_authority_before_after_private_reader_without_mutation(self):
        before = saved.missing.inventory(self.root)
        imports = (builtins.__import__, self.original.__builtins__['__import__'],
                   self.native.daily.authority_for_store, self.native.rescue.verify_boundary)
        with saved._read_only():
            with self.assertRaisesRegex(self.native.daily.DailyAuthorityError, 'DAILY_AUTHORITY_FILE_MISSING'):
                self.original(self.store.parent, 'MORNING', saved.DAY, set(self.keys))
        status, rows = self.call()
        self.assertEqual(status['predictions_emitted'], len(self.keys))
        self.assertEqual(set(rows), set(self.keys))
        for row in rows.values():
            self.assertFalse(row['v53']['formal_use'])
            self.assertEqual(row['v53']['morning']['practical_bets'], ['1-2-3'])
        self.assertEqual(imports, (builtins.__import__, self.original.__builtins__['__import__'],
            self.native.daily.authority_for_store, self.native.rescue.verify_boundary))
        with saved._read_only():
            with self.assertRaisesRegex(self.native.daily.DailyAuthorityError, 'DAILY_AUTHORITY_FILE_MISSING'):
                self.original(self.store.parent, 'MORNING', saved.DAY, set(self.keys))
        self.assertEqual(saved.missing.inventory(self.root), before)
        self.assertFalse((self.root / 'daily-runtime' / saved.DAY).exists())

    def test_native_version_and_buy_set_guards_remain_active(self):
        cases = (
            (lambda p: p['RESULT'].__setitem__('RUNTIME_LOGIC_VERSION', 'WRONG'), 'ABEKEN_V53_SNAPSHOT_VERSION'),
            (lambda p: p['RESULT']['DECISION'].__setitem__('BUY_SET', ['1-2-4']), 'BUY_SET_INCONSISTENT'),
            (lambda p: p.__setitem__('FORMAL_USE', True), 'ABEKEN_V53_FORMAL_WITHOUT_PIN'),
        )
        path = self.store / 'snapshots/morning' / ('abeken-v53-shadow-morning-' + self.keys[0] + '.json')
        original = path.read_bytes()
        for change, code in cases:
            with self.subTest(code=code):
                path.write_bytes(original); self.alter_snapshot(change)
                with self.assertRaisesRegex(ValueError, code): self.call()
        path.write_bytes(original)

    def test_wrong_store_day_and_changed_boundary_or_certificate_are_rejected(self):
        for root, day in ((self.root, saved.DAY), (self.store.parent, '2026-12-06')):
            with self.subTest(root=root, day=day), self.assertRaisesRegex(RuntimeError, 'ABEKEN_BOUNDARY_PROJECTION_SCOPE'):
                self.reader(root, 'MORNING', day, set(self.keys))
        self.cert['abeken_v53']['logic_version'] = 'CHANGED'
        with self.assertRaisesRegex(RuntimeError, 'ABEKEN_BOUNDARY_CHANGED'): self.call()
        self.cert['abeken_v53']['logic_version'] = self.native.v53.RUNTIME_LOGIC_VERSION
        path = self.store.parent / 'boundary.json'; value = json.loads(path.read_bytes())
        value['abeken_v53']['version'] = 'CHANGED'
        path.write_bytes(canonical(value))
        with self.assertRaisesRegex(RuntimeError, 'ABEKEN_BOUNDARY_CHANGED'): self.call()

    def test_self_hash_and_original_response_bytes_are_still_required(self):
        path = self.store.parent / 'boundary.json'; original = path.read_bytes()
        self.cert['authority_sha256'] = 'f' * 64
        path.write_bytes(canonical(self.cert))
        reader = saved._nonformal_abeken_projection(self.original, self.store, self.cert)
        with self.assertRaisesRegex(RuntimeError, 'HASH:authority_sha256'):
            reader(self.store.parent, 'MORNING', saved.DAY, set(self.keys))
        path.write_bytes(original); self.cert.clear(); self.cert.update(json.loads(original))
        response = self.store / 'responses/schedule-b-20261205/response.bin'
        response.write_bytes(response.read_bytes() + b'tampered')
        with self.assertRaisesRegex(self.native.official.PipelineError, 'RESPONSE_RECEIPT_READBACK'):
            self.call()


if __name__ == '__main__':
    unittest.main()
