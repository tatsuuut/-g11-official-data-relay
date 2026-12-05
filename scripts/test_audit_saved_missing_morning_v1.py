"""Synthetic failed-state evidence; no production predictions or requests.

The positive parent/boundary chain uses externally supplied exact approved
private modules. P3 content hashes use the retained native canonical function.
GPG authentication and tar timestamp restoration use their actual
implementations. Source bytes are never embedded in this repo.
"""
import ast
from contextlib import redirect_stdout
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

import audit_saved_missing_morning_v1 as audit
import missing_morning_rescue_v1 as missing
from test_missing_morning_parent_fixture import (
    BASE_KEY, DAY, PARENT_DAY, SOURCE, build_parent_state, canonical, digest,
    load_store_initializer, put,
)

AUTHORITY = os.environ.get('G11_AUTHORITY_TEST_MODULE', '')
RESCUE = os.environ.get('G11_RESCUE_TEST_MODULE', '')
OFFICIAL = os.environ.get('G11_OFFICIAL_TEST_MODULE', '')
P3_CANONICAL_SHA256 = '4fb1aa5d24c82b54aca07265c0a66bc7f85a01b1edc6cbbb289125142f52f8e4'
CREATED = datetime.fromisoformat(DAY + 'T09:35:00+09:00')
NOW = datetime.fromisoformat(DAY + 'T10:00:00+09:00')


def native_canonical_sha():
    root = Path(os.environ.get('G11_SAVED_PROJECTION_SOURCE_ROOT') or Path(OFFICIAL).parents[2])
    path = Path(os.environ.get('G11_P3_CANONICAL_TEST_MODULE') or
                root / 'g11/growth_p3/v1_1/canonical_v1_1.py')
    raw = path.read_bytes()
    if digest(raw) != P3_CANONICAL_SHA256:
        raise AssertionError('Exact approved P3 canonical source required')
    functions = [node for node in ast.parse(raw, filename=str(path)).body
                 if isinstance(node, ast.FunctionDef) and node.name == 'canonical_sha']
    if len(functions) != 1:
        raise AssertionError('Native canonical_sha function required')
    namespace = {'json': json, 'hashlib': hashlib, 'Any': object}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), 'exec'), namespace)
    return namespace['canonical_sha']


def environment(root):
    return {'GITHUB_REPOSITORY': audit.REPOSITORY, 'GITHUB_REF': 'refs/heads/main',
        'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_RUN_ATTEMPT': '1',
        'GITHUB_OUTPUT': str(root / 'output'), 'RUNNER_TEMP': str(root),
        'SELECTED_CHECKPOINT': audit.CACHE_KEY, 'RESTORED_CHECKPOINT': audit.CACHE_KEY,
        'RESTORED_HIT': 'true', 'G11_PRIVATE_REPO_TOKEN': 'synthetic-test-passphrase',
        'G11_MISSING_MORNING_RESCUE': 'true', 'G11_MISSING_MORNING_APPROVED_SOURCE_SHA': SOURCE}


def signed_evidence(state):
    snapshots = {}
    for path in sorted((state / audit.SNAPSHOT_PREFIX).glob('*.json')):
        snapshots[path.relative_to(state).as_posix()] = {'sha256': digest(path.read_bytes()),
            'size': path.stat().st_size, 'tar_mtime_ns': path.stat().st_mtime_ns,
            'mtime_ns': path.stat().st_mtime_ns}
    evidence = {'schema': audit.EVIDENCE_SCHEMA, 'day': DAY, 'parent_day': PARENT_DAY,
        'source_sha': SOURCE, 'boundary_sha256': audit.BOUNDARY_SHA256, **audit.cache_identity(),
        'encrypted_file_sha256': 'a' * 64, 'encrypted_bytes': 100,
        'extractor_sha256': audit.EXTRACT_HELPER_SHA, 'snapshot_files': snapshots}
    evidence['evidence_sha256'] = digest(canonical(evidence))
    return evidence


def resign(evidence):
    evidence.pop('evidence_sha256', None)
    evidence['evidence_sha256'] = digest(canonical(evidence))
    return evidence


class MetadataAndIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, environment(self.root), clear=True).start()
        patch.object(audit, 'datetime', types.SimpleNamespace(now=lambda _: NOW)).start()
        self.row = {'key': audit.CACHE_KEY, 'id': audit.CACHE_ID, 'ref': 'refs/heads/main',
            'size_in_bytes': audit.CACHE_SIZE, 'version': audit.CACHE_VERSION}

    def select(self, rows):
        response = types.SimpleNamespace(returncode=0, stdout=json.dumps({
            'actions_caches': rows, 'total_count': len(rows)}))
        with patch.object(audit.subprocess, 'run', return_value=response):
            return audit.select_checkpoint()

    def test_exact_failed_cache_is_not_publication_evidence(self):
        report = self.select([self.row])
        self.assertEqual(report['cache_id'], audit.CACHE_ID)
        self.assertFalse(report['publication_proven'])
        self.assertEqual((self.root / 'output').read_text(), 'cache_key=' + audit.CACHE_KEY + '\n')

    def test_changed_key_id_size_version_or_ref_cannot_be_selected(self):
        for field, value in [('key', audit.CACHE_KEY + '-1-checkpoint'), ('id', audit.CACHE_ID + 1),
                ('size_in_bytes', audit.CACHE_SIZE + 1), ('version', '0' * 64), ('ref', 'refs/heads/work')]:
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                self.select([{**self.row, field: value}])
        self.assertFalse((self.root / 'output').exists())

    def test_nonmanual_and_clock_override_stop_before_metadata_read(self):
        for change in [{'GITHUB_EVENT_NAME': 'push'}, {'GITHUB_RUN_ATTEMPT': '2'},
                       {'G11_RELAY_NOW_JST': NOW.isoformat()}]:
            with self.subTest(change=change), patch.dict(os.environ, change), \
                    patch.object(audit.subprocess, 'run') as command, self.assertRaises(RuntimeError):
                audit.select_checkpoint()
            command.assert_not_called()

    def test_failed_os_isolation_prevents_any_private_check_or_projection(self):
        bundle = self.root / 'bundle'; bundle.mkdir()
        args = ['audit', 'check', '--state', str(bundle / 'state'), '--source-root', str(bundle / 'source'),
                '--evidence', str(bundle / 'evidence.json'), '--host-netns', '123', '--project']
        output = io.StringIO()
        with patch.object(sys, 'argv', args), \
                patch.object(audit, 'enforce_checker_isolation', side_effect=RuntimeError('STATE_OS_READ_ONLY_REQUIRED')), \
                patch.object(audit, 'verified_saved') as verify, redirect_stdout(output):
            self.assertEqual(audit.main(), 2)
        verify.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())['error_code'], 'STATE_OS_READ_ONLY_REQUIRED')

    def test_primary_inventory_remains_visible_when_optional_projection_fails(self):
        bundle = self.root / 'bundle'; bundle.mkdir()
        put(bundle, 'evidence.json', {})
        args = ['audit', 'check', '--state', str(bundle / 'state'), '--source-root', str(bundle / 'source'),
                '--evidence', str(bundle / 'evidence.json'), '--host-netns', '123', '--project']
        projector = types.ModuleType('saved_missing_morning_projection_v1')
        def blocked(*_): raise RuntimeError('SAVED_PROJECTION_NOT_VERIFIED')
        projector.project_saved = blocked
        report = {'status': 'SAVED_RESCUE_SNAPSHOT_INVENTORY_VERIFIED', 'publication_proven': False}
        output = io.StringIO()
        with patch.object(sys, 'argv', args), patch.dict(sys.modules, {projector.__name__: projector}), \
                patch.object(audit, 'enforce_checker_isolation'), \
                patch.object(audit, 'verified_saved', return_value={'report': report}), redirect_stdout(output):
            self.assertEqual(audit.main(), 2)
        lines = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(lines[0], report)
        self.assertEqual(lines[1]['error_code'], 'SAVED_PROJECTION_NOT_VERIFIED')


@unittest.skipUnless(AUTHORITY and RESCUE and OFFICIAL, 'three external approved modules required')
class ActualRetainedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.native_sha = native_canonical_sha()
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'original'
        self.fixture = build_parent_state(self.state, Path(AUTHORITY),
            rescue_module_path=Path(RESCUE), official_module_path=Path(OFFICIAL))
        self.source = self.fixture['source_root']
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, environment(self.root), clear=False).start()
        patch.object(missing, 'clock', return_value=CREATED).start()
        missing.preserve_previous_night(self.state, DAY, BASE_KEY, SOURCE)
        for name in ('manifest.json', 'scope.json', 'responses', 'rejected-responses', 'snapshots', 'ledger'):
            path = self.state / 'store' / name
            if path.is_dir(): shutil.rmtree(path)
            elif path.exists(): path.unlink()
        put(self.state, 'relay-state.json', {'SCHEMA': 'G11_PRIVATE_PUBLIC_RELAY_STATE_V1',
            'OPERATIONAL_DATE_JST': DAY, 'MORNING_COMPLETE': False})
        modules = {'g11': types.ModuleType('g11'), 'g11.canonical': types.ModuleType('g11.canonical'),
            'g11.canonical.official_pipeline': load_store_initializer(Path(OFFICIAL))}
        absence = {'schema': 'G11_EXPLICIT_DAY_FEED_ABSENCE_V1', 'operational_date_jst': DAY,
            'status': 404, 'parent_feed_sha256': 'a' * 64, 'observed_at_jst': CREATED.isoformat()}
        with patch.dict(sys.modules, modules), patch.object(missing, '_confirm_site_absence', return_value=absence):
            cert = missing.freeze(self.state, DAY, SOURCE, self.source)
        patch.object(audit, 'BOUNDARY_SHA256', cert['authority_sha256']).start()
        patch.object(missing, 'clock', return_value=NOW).start()
        self.cert = cert
        self.keys = ['20261205-01-01', '20261205-01-02']
        response = b'SYNTHETIC OFFICIAL BYTES; NEVER DOWNLOADED\n'
        self.receipt = {'SCHEMA': 'G11_CANONICAL_OFFICIAL_RESPONSE_RECEIPT',
            'SOURCE_ID': 'schedule-b-20261205', 'STATUS': 'HTTP_200_BYTE_EXACT_READBACK',
            'URL': 'https://www1.mbrace.or.jp/od2/B/202612/b261205.lzh',
            'FINAL_URL': 'https://www1.mbrace.or.jp/od2/B/202612/b261205.lzh',
            'HOST': 'www1.mbrace.or.jp', 'SIZE_BYTES': len(response), 'SHA256': digest(response),
            'CAPTURED_AT_JST': DAY + 'T09:40:00+09:00'}
        put(self.state, 'rescue/store/responses/schedule-b-20261205/receipt.json', self.receipt)
        put(self.state, 'rescue/store/responses/schedule-b-20261205/response.bin', response)
        official = self.snapshot('official-day-input', {'OPERATIONAL_DATE_JST': DAY, 'RACES': [
            {'operational_date': DAY, 'venue_code': '01', 'race_no': 1, 'deadline_jst': DAY + 'T09:55:00+09:00'},
            {'operational_date': DAY, 'venue_code': '01', 'race_no': 2, 'deadline_jst': DAY + 'T10:30:00+09:00'}]}, '09:40:00')
        self.snapshot('workbook-projection', {'OPERATIONAL_DATE_JST': DAY,
            'LOCK49_FIELDS': ['標準レースキー'], 'LOCK49_ROWS': [[key] for key in self.keys]}, '09:41:00')
        for key in self.keys:
            original = self.snapshot('prediction-' + key, {'STATUS': 'MORNING_PREDICTION_COMPLETE_NO_MARKET_ODDS',
                'RACE_KEY': key, 'INPUT_SNAPSHOT_SHA256': official, 'PURCHASE_EXECUTED': False}, '09:41:00')
            current = {'SCHEMA': 'G11_CURRENT_GROWTH_P3_RUNTIME_V1',
                'STATUS': 'CURRENT_GROWTH_P3_MORNING_FORMAL_OUTPUT', 'RACE_ID': key, 'SNAPSHOT': 'MORNING',
                'INPUT_PREDICTION_SNAPSHOT_SHA256': original}
            current['CONTENT_SHA256'] = self.native_sha(current)
            self.snapshot('current-growth-p3-' + key, current, '09:42:00')
            self.snapshot('abeken-v53-shadow-morning-' + key, {'STATUS': 'ABEKEN_V53_MORNING_READY',
                'RACE_KEY': key, 'INPUT_SNAPSHOT_SHA256': official, 'RESULT': {'STATUS': 'READY',
                    'SNAPSHOT_TYPE': 'MORNING', 'RACE_ID': key, 'RACE_DATE': DAY,
                    'RUNTIME_LOGIC_VERSION': cert['abeken_v53']['logic_version'],
                    'LEGACY_45_FALLBACK': False, 'LOCKED_AT': DAY + 'T09:41:00+09:00'}}, '09:41:01')
        put(self.state, 'recovery-failures/' + DAY + '/' + audit.FAILED_RUN + '.json', {
            'at_jst': DAY + 'T09:50:00+09:00', 'source_sha': SOURCE, 'reason': 'WILD_BET_RUNTIME_STATUS'})
        self.evidence = signed_evidence(self.state)

    def snapshot(self, name, payload, time):
        value = {'SCHEMA': 'G11_CANONICAL_PARSED_SNAPSHOT', 'STAGE': 'MORNING', 'NAME': name,
            'SOURCE_SHA256': [self.receipt['SHA256']], 'SOURCE_RECEIPTS': [self.receipt], 'PAYLOAD': payload}
        path = put(self.state, audit.SNAPSHOT_PREFIX + name + '.json', value)
        ns = int(datetime.fromisoformat(DAY + 'T' + time + '+09:00').timestamp()) * 1000000000
        os.utime(path, ns=(ns, ns))
        return digest(path.read_bytes())

    def verify(self, evidence=None):
        return audit.verified_saved(self.state, self.source, evidence or self.evidence, NOW)

    def test_real_parent_boundary_source_and_saved_pairs_are_read_only(self):
        before = missing.inventory(self.state)
        mtimes = {p: p.stat().st_mtime_ns for p in self.state.rglob('*') if p.is_file()}
        value = self.verify()
        self.assertEqual(value['report']['verified_saved_pairs'], 2)
        self.assertEqual(value['report']['now_expired_saved_pairs'], 1)
        self.assertEqual(value['report']['publication_margin_saved_pairs'], 1)
        self.assertEqual(set(value['rows']), set(self.keys))
        self.assertTrue(value['report']['generation_evidence_absent'])
        self.assertFalse(value['report']['publication_proven'])
        self.assertEqual(missing.inventory(self.state), before)
        self.assertEqual({p: p.stat().st_mtime_ns for p in mtimes}, mtimes)
        self.assertFalse((self.state / 'daily-runtime' / DAY).exists())

    def test_native_p3_content_hash_passes_and_lf_less_digest_is_rejected(self):
        self.assertEqual(self.verify()['report']['verified_saved_pairs'], 2)
        path = self.state / audit.SNAPSHOT_PREFIX / ('current-growth-p3-' + self.keys[0] + '.json')
        saved_time = path.stat().st_mtime_ns
        value = json.loads(path.read_bytes()); payload = value['PAYLOAD']
        native_digest = payload.pop('CONTENT_SHA256')
        self.assertEqual(native_digest, self.native_sha(payload))
        lf_less_digest = digest(canonical(payload))
        self.assertNotEqual(native_digest, lf_less_digest)
        payload['CONTENT_SHA256'] = lf_less_digest
        path.write_bytes(canonical(value) + b'\n'); os.utime(path, ns=(saved_time, saved_time))
        with self.assertRaisesRegex(RuntimeError, 'P3_SAVED_INPUT_CHAIN'):
            self.verify(signed_evidence(self.state))

    def test_rehashed_wrong_cache_or_boundary_cannot_be_admitted(self):
        for field, value in [('cache_id', audit.CACHE_ID + 1), ('cache_version', '0' * 64),
                             ('boundary_sha256', '0' * 64), ('source_sha', 'a' * 40)]:
            altered = resign({**self.evidence, field: value})
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, 'EVIDENCE_SCOPE'):
                self.verify(altered)

    def test_changed_snapshot_mtime_or_bytes_is_rejected(self):
        path = self.state / audit.SNAPSHOT_PREFIX / ('current-growth-p3-' + self.keys[0] + '.json')
        ns = path.stat().st_mtime_ns
        os.utime(path, ns=(ns, ns + 1000000000))
        with self.assertRaisesRegex(RuntimeError, 'SNAPSHOT_BYTES_OR_TIME_CHANGED'): self.verify()
        os.utime(path, ns=(ns, ns)); path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaisesRegex(RuntimeError, 'SNAPSHOT_BYTES_OR_TIME_CHANGED'): self.verify()

    def test_rehashed_late_original_snapshot_is_not_backdated(self):
        path = self.state / audit.SNAPSHOT_PREFIX / ('current-growth-p3-' + self.keys[0] + '.json')
        late = int(datetime.fromisoformat(DAY + 'T09:56:00+09:00').timestamp()) * 1000000000
        os.utime(path, ns=(late, late))
        evidence = signed_evidence(self.state)
        with self.assertRaisesRegex(RuntimeError, 'P3_ORIGINAL_LOCK_TIME'): self.verify(evidence)

    def test_rehashed_current_p3_cannot_bind_a_different_original_prediction(self):
        path = self.state / audit.SNAPSHOT_PREFIX / ('current-growth-p3-' + self.keys[0] + '.json')
        saved_time = path.stat().st_mtime_ns
        value = json.loads(path.read_bytes()); payload = value['PAYLOAD']
        payload['INPUT_PREDICTION_SNAPSHOT_SHA256'] = 'f' * 64
        payload.pop('CONTENT_SHA256'); payload['CONTENT_SHA256'] = self.native_sha(payload)
        path.write_bytes(canonical(value) + b'\n'); os.utime(path, ns=(saved_time, saved_time))
        with self.assertRaisesRegex(RuntimeError, 'P3_SAVED_INPUT_CHAIN'):
            self.verify(signed_evidence(self.state))

    def test_v53_without_current_p3_still_requires_valid_input_and_time(self):
        (self.state / audit.SNAPSHOT_PREFIX / ('current-growth-p3-' + self.keys[0] + '.json')).unlink()
        path = self.state / audit.SNAPSHOT_PREFIX / ('abeken-v53-shadow-morning-' + self.keys[0] + '.json')
        saved_time = path.stat().st_mtime_ns
        value = json.loads(path.read_bytes()); value['PAYLOAD']['INPUT_SNAPSHOT_SHA256'] = 'f' * 64
        path.write_bytes(canonical(value) + b'\n'); os.utime(path, ns=(saved_time, saved_time))
        with self.assertRaisesRegex(RuntimeError, 'V53_SAVED_INPUT_CHAIN'):
            self.verify(signed_evidence(self.state))

    def test_changed_source_model_parent_and_response_fail_their_verifiers(self):
        for path in [self.source / 'g11/relay/daily_runtime_authority_v1.py',
                     self.state / 'rescue/store' / self.fixture['model_name'],
                     self.state / missing.PARENT_ROOT / PARENT_DAY / 'store/snapshots/morning/synthetic-test-lock.json',
                     self.state / 'rescue/store/responses/schedule-b-20261205/response.bin']:
            raw = path.read_bytes(); path.write_bytes(raw + b'changed')
            try:
                with self.subTest(path=path.name), self.assertRaises(RuntimeError): self.verify()
            finally:
                path.write_bytes(raw)

    def test_existing_baseline_is_reported_as_a_scope_failure_not_absence(self):
        put(self.state, 'rescue/feed.json', {'unexpected': True})
        with self.assertRaisesRegex(RuntimeError, 'BASELINE_OR_DELIVERY_ALREADY_EXISTS'): self.verify()

    def test_current_result_receipt_is_never_admitted(self):
        for receipt in [{'SOURCE_ID': 'result-k-20261205'}, {'URL': 'https://example.invalid/raceresult'},
                        {'FINAL_URL': 'https://www1.mbrace.or.jp/od2/K/202612/k261205.lzh'}]:
            with self.subTest(receipt=receipt), self.assertRaisesRegex(RuntimeError, 'CURRENT_RESULTS'):
                audit.no_current_results(receipt)

    def test_real_authenticated_full_extract_preserves_original_tar_times_and_source(self):
        required = os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS') == '1'
        if not shutil.which('gpg'):
            if required: self.fail('Real GPG authentication is required in CI')
            self.skipTest('real GPG required')
        home = self.root / 'gnupg'; home.mkdir(mode=0o700)
        archive = self.root / 'input.tgz'; cipher = self.root / 'state.tgz.gpg'
        with tarfile.open(archive, 'w:gz') as handle:
            for path in sorted(self.state.rglob('*')):
                if path.is_file(): handle.add(path, arcname=path.relative_to(self.state).as_posix())
        bundle = self.root / 'bundle'; bundle.mkdir(mode=0o700)
        destination, source, evidence_path = bundle / 'state', bundle / 'source', bundle / 'evidence.json'
        with patch.dict(os.environ, {'GNUPGHOME': str(home)}):
            result = subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
                '--passphrase-fd', '0', '--no-symkey-cache', '--s2k-count', '65536',
                '--symmetric', '--cipher-algo', 'AES256', '--output', str(cipher), str(archive)],
                input=b'synthetic-test-passphrase\n', capture_output=True, timeout=30, check=False)
            if result.returncode and b'failed to start gpg-agent' in result.stderr:
                if required: self.fail('Real GPG authentication is required in CI')
                self.skipTest('Local GPG agent unavailable; CI authentication remains required')
            result.check_returncode()
            report = audit.extract_checkpoint(cipher, destination, evidence_path, source)
        evidence = json.loads(evidence_path.read_bytes())
        result = audit.verified_saved(destination, source, evidence, NOW)
        self.assertEqual(result['report']['verified_saved_pairs'], 2)
        self.assertEqual(report['encrypted_file_sha256'], digest(cipher.read_bytes()))
        self.assertFalse((bundle / 'authenticated.tgz').exists())
        self.assertEqual(missing.inventory(destination), missing.inventory(self.state))
        self.assertEqual(missing.inventory(source), missing.inventory(self.source))
        for name, entry in evidence['snapshot_files'].items():
            self.assertEqual(entry['tar_mtime_ns'], (self.state / name).stat().st_mtime_ns)
            self.assertEqual(entry['mtime_ns'], (destination / name).stat().st_mtime_ns)

    def test_failed_authentication_never_extracts_or_restores_source(self):
        cipher = self.root / 'invalid.gpg'; cipher.write_bytes(b'not authenticated')
        bundle = self.root / 'bundle'; bundle.mkdir(mode=0o700)
        with patch.object(audit.subprocess, 'run', return_value=types.SimpleNamespace(returncode=2)), \
                patch('extract_runtime_state_v1.extract_complete_state') as extract, \
                patch.object(missing, 'restore_source') as restore, self.assertRaisesRegex(RuntimeError, 'AUTHENTICATION_FAILED'):
            audit.extract_checkpoint(cipher, bundle / 'state', bundle / 'evidence.json', bundle / 'source')
        extract.assert_not_called(); restore.assert_not_called()
        self.assertFalse((bundle / 'state').exists())
        self.assertFalse((bundle / 'evidence.json').exists())


if __name__ == '__main__':
    unittest.main()
