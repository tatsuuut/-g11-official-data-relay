"""Real retained-authority trust chain plus bounded initial rescue orchestration.

Set G11_AUTHORITY_TEST_MODULE, G11_RESCUE_TEST_MODULE and
G11_OFFICIAL_TEST_MODULE to independently verified private source files.
Their bytes are never included in this repo.
All data are synthetic; authentication transport and Site responses are mocked,
but source archive, parent NIGHT, LOCK, model and receipt verification are real.
No official input request or prediction runs in these tests.
"""
from contextlib import contextmanager, redirect_stdout
from datetime import datetime
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

import compact_publication_checkpoint_v1 as compact
import daily_runtime_bootstrap_v1 as bootstrap
import missing_morning_rescue_v1 as missing
import rescue_night_result_parser_v1 as parser
from test_missing_morning_parent_fixture import (
    build_parent_state, load_store_initializer, DAY, PARENT_DAY, SOURCE,
)

AUTHORITY = os.environ.get('G11_AUTHORITY_TEST_MODULE', '')
RESCUE = os.environ.get('G11_RESCUE_TEST_MODULE', '')
OFFICIAL = os.environ.get('G11_OFFICIAL_TEST_MODULE', '')
NOW = datetime.fromisoformat('2026-12-05T09:00:00+09:00')


@unittest.skipUnless(AUTHORITY and RESCUE and OFFICIAL, 'three external exact private modules are required')
class RetainedAuthorityBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = self.root / 'original'
        self.fixture = build_parent_state(self.original, Path(AUTHORITY),
            rescue_module_path=Path(RESCUE), official_module_path=Path(OFFICIAL))
        self.work = self.root / 'work'
        self.work.mkdir()
        self.before_cwd = Path.cwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, self.before_cwd)
        self.addCleanup(patch.stopall)
        patch.object(missing, 'clock', return_value=NOW).start()
        patch.dict(os.environ, {'G11_MISSING_MORNING_RESCUE': 'true',
            'G11_MISSING_MORNING_APPROVED_SOURCE_SHA': SOURCE,
            'RUNNER_TEMP': str(self.root), 'G11_APP_ORIGIN': missing.SITE}).start()
        Path('.relay-output').mkdir()
        Path('.relay-cache').mkdir()
        Path('.relay-cache/state.tgz.gpg').write_bytes(b'AUTHENTICATION TRANSPORT TEST DOUBLE')
        self.plain = self.root / 'authenticated-fixture.tgz'
        self.state = self.work / '.relay-state'

    def archive(self):
        with tarfile.open(self.plain, 'w:gz') as handle:
            for path in sorted(self.original.rglob('*')):
                if path.is_file():
                    handle.add(path, arcname=path.relative_to(self.original).as_posix())

    def restore(self):
        self.archive()
        with patch.object(compact, 'decrypt', side_effect=lambda _, path: shutil.copyfile(self.plain, path)):
            compact.restore(DAY, self.fixture['base_key'])

    @contextmanager
    def imported_source(self, source):
        previous_path = sys.path[:]
        previous = {k: v for k, v in sys.modules.items() if k == 'g11' or k.startswith('g11.')}
        for key in previous:
            sys.modules.pop(key, None)
        sys.path.insert(0, str(source))
        try:
            recovery = importlib.import_module('g11.relay.delayed_morning_recovery_v1')
            canonical = types.ModuleType('g11.canonical')
            canonical.__path__ = []
            official = load_store_initializer(source / 'g11/canonical/official_pipeline.py')
            canonical.official_pipeline = official
            sys.modules['g11.canonical'] = canonical
            sys.modules['g11.canonical.official_pipeline'] = official
            old_cwd = Path.cwd()
            os.chdir(source)
            try:
                yield recovery
            finally:
                os.chdir(old_cwd)
        finally:
            sys.path[:] = previous_path
            for key in list(sys.modules):
                if key == 'g11' or key.startswith('g11.'):
                    sys.modules.pop(key, None)
            sys.modules.update(previous)

    def absence(self):
        return {'schema': 'G11_EXPLICIT_DAY_FEED_ABSENCE_V1', 'operational_date_jst': DAY,
                'status': 404, 'parent_feed_sha256': '9' * 64, 'observed_at_jst': NOW.isoformat()}

    def arguments(self, run_id):
        return ['--state', str(self.state), '--date', DAY, '--source-sha', SOURCE,
                '--output', str(self.work / 'feed.json'), '--run-id', str(run_id)]

    def test_real_parent_verified_before_reset_and_source_restored_without_today_authority(self):
        original = missing.inventory(self.original)
        audit = missing.audit_previous_night(self.original, PARENT_DAY, SOURCE)
        self.assertEqual(audit['status'], 'PREVIOUS_NIGHT_RESCUE_PARENT_VERIFIED')
        self.restore()
        self.assertEqual(missing.inventory(self.original), original)
        self.assertFalse((self.root / 'g11-relay-state.tgz').exists())
        self.assertTrue((self.work / '.relay-cache/state.tgz.gpg').is_file())
        self.assertTrue((self.work / '.relay-output/base-inventory.json').is_file())
        self.assertEqual(missing.inventory(self.state / 'store/snapshots'), {})
        retained = self.state / missing.PARENT_ROOT / PARENT_DAY
        self.assertTrue((retained / 'store/snapshots/night/official-day-results.json').is_file())
        self.assertEqual(missing.verify_parent(self.state, DAY), self.fixture['owner'])
        # Even a legacy caller-provided before-08 clock cannot create MORNING.
        route = bootstrap.recovery_route(self.state, DAY, 'morning',
            datetime.fromisoformat('2026-12-05T07:00:00+09:00'))
        self.assertEqual(route['phase'], 'same-day-rescue')
        source = self.work / 'runtime-source'
        prepared = bootstrap.prepare(self.state, DAY, route['phase'], source)
        self.assertEqual(prepared['source_sha'], SOURCE)
        self.assertEqual(prepared['checkout_candidate'], 'false')
        self.assertEqual(self.fixture['daily'].source_inventory(source), self.fixture['owner']['source_files'])
        self.assertFalse((self.state / 'daily-runtime' / DAY).exists())
        with self.assertRaisesRegex(RuntimeError, 'REQUIRES_RESCUE_PHASE'):
            bootstrap.prepare(self.state, DAY, 'morning', self.work / 'forbidden-source')

    def test_missing_previous_completion_receipt_stops_before_any_reset(self):
        (self.original / 'daily-runtime' / PARENT_DAY / 'daily-operation-complete.json').unlink()
        with self.assertRaises(RuntimeError):
            self.restore()
        self.assertTrue((self.root / 'g11-relay-state.tgz').is_file())
        self.assertTrue((self.state / 'store/snapshots/night/official-day-results.json').is_file())
        self.assertEqual(json.loads((self.state / 'relay-state.json').read_bytes())['OPERATIONAL_DATE_JST'], PARENT_DAY)
        self.assertFalse((self.state / 'daily-runtime' / DAY).exists())
        self.assertFalse((self.state / 'rescue/boundary.json').exists())

    def test_without_opt_in_existing_cross_day_restore_remains_normal(self):
        with patch.dict(os.environ, {'G11_MISSING_MORNING_RESCUE': 'false'}):
            self.restore()
        self.assertTrue((self.root / 'g11-relay-state.tgz').is_file())
        self.assertFalse(missing.has_retained_parent(self.state, DAY))
        self.assertEqual(missing.inventory(self.state / 'store/snapshots'), {})
        self.assertFalse((self.state / 'daily-runtime' / DAY).exists())

    def test_retained_parent_alone_cannot_create_boundary_without_initial_opt_in(self):
        self.restore()
        source = self.work / 'runtime-source'
        bootstrap.prepare(self.state, DAY, 'same-day-rescue', source)
        before = missing.inventory(self.state)
        with patch.dict(os.environ, {'G11_MISSING_MORNING_RESCUE': 'false'}):
            with self.assertRaisesRegex(RuntimeError, 'INITIAL_ADMISSION_REQUIRED'):
                bootstrap.recovery_route(self.state, DAY, 'same-day-rescue')
            with self.assertRaisesRegex(RuntimeError, 'INITIAL_ADMISSION_REQUIRED'):
                bootstrap.prepare(self.state, DAY, 'same-day-rescue', self.work / 'another-source')
            with patch.object(missing, '_confirm_site_absence') as site:
                with self.assertRaisesRegex(RuntimeError, 'INITIAL_ADMISSION_REQUIRED'):
                    missing.freeze(self.state, DAY, SOURCE, source)
                site.assert_not_called()
        self.assertEqual(missing.inventory(self.state), before)
        self.assertFalse((self.state / 'rescue/boundary.json').exists())

    def test_actual_imported_rescue_boundary_and_initial_cli_are_scoped(self):
        self.restore()
        source = self.work / 'runtime-source'
        bootstrap.prepare(self.state, DAY, 'same-day-rescue', source)
        with self.imported_source(source) as recovery:
            original_freeze, original_verify = recovery.freeze, recovery.verify_boundary
            calls = []
            def synthetic_run(state, day, output, sha, run_id):
                calls.append(run_id)
                cert = recovery.freeze(state, day, sha)
                recovery.verify_boundary(state / 'rescue', day)
                feed = {'synthetic_test_only': True, 'same_day_rescue':
                        {'authority_sha256': cert['authority_sha256'], 'rescued_race_count': 1}}
                output.write_text(json.dumps(feed))
                return feed
            stream = io.StringIO()
            with patch.object(missing, '_confirm_site_absence', return_value=self.absence()), \
                    patch.object(recovery, 'run', side_effect=synthetic_run), redirect_stdout(stream):
                self.assertTrue(parser.run_missing_parent_cli(self.arguments(101)))
            self.assertEqual(calls, [101])
            result = json.loads(stream.getvalue().splitlines()[-1])
            self.assertEqual(result['STATUS'], 'DELAYED_RECOVERY_SAVED')
            self.assertEqual(result['NORMAL_MORNING_LOCKS'], 0)
            self.assertFalse(result['RESULTS_USED'])
            self.assertIs(recovery.freeze, original_freeze)
            self.assertIs(recovery.verify_boundary, original_verify)
            cert = missing.verify_boundary(self.state / 'rescue', DAY, source_root=source)
            self.assertTrue(missing.is_missing_parent(cert))
            self.assertFalse((self.state / 'daily-runtime' / DAY).exists())
            self.assertEqual(missing.inventory(self.state / 'store/snapshots'), {})

    def test_real_initializer_requires_parent_and_freeze_creates_only_that_parent(self):
        self.restore()
        source = self.work / 'runtime-source'
        bootstrap.prepare(self.state, DAY, 'same-day-rescue', source)
        root = self.state / 'rescue'
        store = root / 'store'
        self.assertFalse(root.exists())
        with self.imported_source(source):
            official = sys.modules['g11.canonical.official_pipeline']
            # Reproduce the production failure with the unmodified initializer.
            with self.assertRaisesRegex(official.PipelineError, 'STORE_ROOT_PRECONDITION'):
                official.OfficialArtifactStore.initialize(store, DAY, None, NOW.isoformat())
            self.assertFalse(root.exists())
            with patch.object(missing, '_confirm_site_absence', return_value=self.absence()):
                cert = missing.freeze(self.state, DAY, SOURCE, source)
            self.assertTrue(official._safe_directory(root))
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            manifest_bytes = (store / 'manifest.json').read_bytes()
            manifest = json.loads(manifest_bytes)
            self.assertEqual(manifest['OPERATIONAL_DATE_JST'], DAY)
            self.assertEqual(manifest['CREATED_AT_JST'], NOW.isoformat())
            self.assertEqual(manifest['DYNAMIC_REQUEST_CAP'], 12)
            self.assertEqual(manifest['STATUS'], 'ACTIVE_PARTIAL_NOT_PROMOTED')
            self.assertTrue((store / 'ledger/manifest.json').is_file())
            self.assertEqual(missing.verify_boundary(root, DAY, source_root=source), cert)
            self.assertFalse(cert['canonical_morning_promoted'])
            self.assertFalse((self.state / 'daily-runtime' / DAY).exists())
            self.assertEqual(missing.inventory(self.state / 'store/snapshots'), {})
            # The parent repair does not weaken date or existing-store guards.
            wrong_date = root / 'wrong-date-store'
            with self.assertRaisesRegex(official.PipelineError, 'STORE_ROOT_PRECONDITION'):
                official.OfficialArtifactStore.initialize(wrong_date, PARENT_DAY, None, NOW.isoformat())
            self.assertFalse(wrong_date.exists())
            with self.assertRaisesRegex(official.PipelineError, 'STORE_ROOT_PRECONDITION'):
                official.OfficialArtifactStore.initialize(store, DAY, None, NOW.isoformat())
            self.assertEqual((store / 'manifest.json').read_bytes(), manifest_bytes)

    def test_initial_failure_receipts_are_immutable_and_two_attempts_cap_remains(self):
        self.restore()
        source = self.work / 'runtime-source'
        bootstrap.prepare(self.state, DAY, 'same-day-rescue', source)
        with self.imported_source(source) as recovery:
            with patch.object(recovery, 'run', side_effect=RuntimeError('SYNTHETIC_ACQUISITION_FAILURE')) as runner:
                for run_id in (201, 201, 202):
                    with self.assertRaisesRegex(RuntimeError, 'SYNTHETIC_ACQUISITION_FAILURE'):
                        parser.run_missing_parent_cli(self.arguments(run_id))
                    if run_id == 201:
                        receipt = (self.state / 'recovery-failures' / DAY / '201.json').read_bytes()
                self.assertEqual((self.state / 'recovery-failures' / DAY / '201.json').read_bytes(), receipt)
                with self.assertRaisesRegex(RuntimeError, 'BOUNDED_ATTEMPTS_EXHAUSTED'):
                    parser.run_missing_parent_cli(self.arguments(203))
                self.assertEqual(runner.call_count, 3)
            self.assertFalse((self.state / 'daily-runtime' / DAY).exists())
            self.assertEqual(missing.inventory(self.state / 'store/snapshots'), {})


if __name__ == '__main__':
    unittest.main()
