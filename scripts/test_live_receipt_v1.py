"""Offline LIVE receipt hand-off against synthetic state, with genuine local GPG."""
from contextlib import chdir
from datetime import datetime
from hashlib import sha256
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import compact_runtime_recovery_v1 as recovery
import encrypt_runtime_state_v1 as ck
import live_receipt_v1 as receipt
from postprocess_delivery_v1 import verified_publication


DAY = '2026-12-28'
OTHER = '2026-12-27'
FULL = f'g11-state-v4-published-{DAY}-42-1-checkpoint'
ROOT = Path('.relay-state')
OUT = Path('.relay-output')
CIPHER = Path('.relay-cache/state.tgz.gpg')
PROOF = OUT / 'publication-state.sha256'
INDEX = OUT / 'base-inventory.json'
BEFORE = OUT / 'receipt-before.json'
SIDE = OUT / 'site-receipt.gpg'
ACCEPTED = OUT / 'hot-delta-accepted'
READBACK = OUT / 'hot-delta-readback.json'
FOLDER = 'daily-runtime/' + DAY
PREFIX = FOLDER + '/delivery/PREDEADLINE/'
MODEL = 'store/model.bin'
P3 = f'store/g11/p3-true-only-v2/{DAY}/morning_tactical_head.py.bin'
AM = 'store/snapshots/morning/plan.json'
LIVE = 'store/snapshots/predeadline/LOCK.json'
OWNER = FOLDER + '/authority.json'
REJECTED = (ValueError, OSError, RuntimeError, subprocess.CalledProcessError)


def digest(raw):
    return sha256(raw).hexdigest()


def signed(data, name):
    return {**data, name: digest(ck.canonical(data))}


AUTH = signed({'immutable': True, 'runtime_source_sha': 'a' * 40,
               'operational_date_jst': DAY, 'schema': 'G11_DAILY_RUNTIME_AUTHORITY_V1',
               'model_files': {'model.bin': {}}}, 'authority_sha256')
ACK = digest(b'site accepted 2')
GET = ck.canonical({'stage': 'PREDEADLINE', 'operational_date_jst': DAY, 'status': 'PASS',
                    'daily_runtime': {**AUTH, 'phase': 'PREDEADLINE'},
                    'source': {'github_sha': AUTH['runtime_source_sha']}})
NAME = PREFIX + ACK + '.json'
FIRST = digest(b'accepted 1')
PRIOR = PREFIX + FIRST + '.json'


def evidence(ack=ACK, body=GET, **changes):
    data = {'schema': 'G11_DAILY_SITE_DELIVERY_RECEIPT_V1', 'operational_date_jst': DAY,
            'phase': 'PREDEADLINE', 'authority_sha256': AUTH['authority_sha256'],
            'runtime_source_sha': AUTH['runtime_source_sha'], 'site_payload_sha256': ack,
            'site_get_sha256': digest(body), 'http_success': True, 'site_get_readback': 'PASS'}
    data.update(changes)
    return ck.canonical(signed(data, 'receipt_sha256')) + b'\n'


def put(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(0o600)


def advance(root, run):
    gate = {'CRITICAL_CHECKPOINT_STATUS': 'PASS', 'SCHEMA': 'G11_PREDEADLINE_CRITICAL_CHECKPOINT_V1',
            'OPERATIONAL_DATE': DAY, 'LAST_CRITICAL_RUN_ID': str(run), 'POST_DEADLINE_GENERATION': 0,
            'LAST_TIMELY_SOURCE_COUNT': 1, 'AUTHORITY_SHA256': AUTH['authority_sha256'],
            'RUNTIME_SOURCE_SHA': AUTH['runtime_source_sha']}
    ck.atomic_json(root / 'relay-state.json', {'MORNING_COMPLETE': True,
                   'OPERATIONAL_DATE_JST': DAY, 'CRITICAL': gate})


class ReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # An empty keyring prevents the test from touching any real GPG configuration.
        required = (os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS') == '1'
                    or os.environ.get('GITHUB_ACTIONS') == 'true')
        cls.home = cls.enterClassContext(tempfile.TemporaryDirectory(prefix='rr-', dir='/tmp'))
        cls.enterClassContext(patch.dict(os.environ, {
            'PATH': os.environ['PATH'], 'HOME': cls.home, 'GNUPGHOME': cls.home,
            'GITHUB_REPOSITORY': 'tatsuuut/-g11-official-data-relay',
            'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ID': '42', 'GITHUB_RUN_ATTEMPT': '1',
            'G11_PRIVATE_REPO_TOKEN': secrets.token_hex(24)}, clear=True))
        if shutil.which('gpgconf'):
            cls.addClassCleanup(subprocess.run, ['gpgconf', '--homedir', cls.home,
                                '--kill', 'gpg-agent'], capture_output=True, check=False)

        probe = subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
                                '--passphrase-fd', '0', '--symmetric', '--output',
                                str(Path(cls.home) / 'probe.gpg'), __file__],
                               input=b'local-probe-only\n', capture_output=True)
        cls.gpg = probe.returncode == 0
        if not cls.gpg:
            if required or b'agent' not in probe.stderr.lower():
                raise AssertionError('Real GPG is mandatory in contract CI')
            # The offline executor may disallow even the GPG agent's local socket.
            # This stand-in models opaque storage only, never verifies real GPG.
            records = {}

            def write(src, dst, fd):
                token = secrets.token_bytes(48)
                records[token, os.read(fd, 4096)] = Path(src).read_bytes()
                put(dst, token)

            def recover(src, dst):
                key = (Path(src).read_bytes(), receipt.publication.secret())
                if key not in records:
                    raise ValueError('unrecognized local fixture')
                put(dst, records[key])

            cls.enterClassContext(patch.object(ck, 'encrypt_gzip_file', write))
            cls.enterClassContext(patch.object(receipt.publication, 'decrypt', recover))

    def test_real_gpg_required_in_ci(self):
        if not self.gpg:
            self.skipTest('socket unavailable, storage stand-in limited to local tests')
        self.start_reader()
        receipt.restore(FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.target)

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(folder))
        self.enterContext(patch.dict(os.environ, {'RUNNER_TEMP': folder,
                          'GITHUB_OUTPUT': str(Path.cwd() / 'outputs')}))
        self.visibility = self.enterContext(patch.object(receipt.publication, 'require_remote_base'))
        advance(ROOT, 42)
        ck.atomic_json(ROOT / OWNER, AUTH)
        put(ROOT / MODEL, b'model')
        put(ROOT / P3, b'tactical')
        put(ROOT / AM, b'[]')
        put(ROOT / LIVE, b'{"saved":true}\n')
        (ROOT / 'store/empty').mkdir(mode=0o700)
        put(ROOT / PRIOR, evidence(FIRST, b'first'))
        self.base = ck.snapshot_state(ROOT)
        put(CIPHER, b'placeholder for previously authenticated full cipher')
        self.base_hash = ck.file_sha(CIPHER)
        put(PROOF, f'{self.base_hash}  {CIPHER}\n'.encode())

    def published(self):
        receipt.prepare(DAY)
        self.assertTrue(BEFORE.is_file())
        put(ACCEPTED, (ACK + '\n').encode())
        put(READBACK, GET)
        put(ROOT / NAME, evidence())
        self.target = ck.snapshot_state(ROOT)

    def seal(self):
        self.published()
        key = receipt.seal(DAY)
        self.assertEqual(key, 'g11-site-receipt-v1-' + FULL)
        self.assertTrue(SIDE.stat().st_size > 0)
        self.assertNotIn(evidence(), SIDE.read_bytes())
        self.assertEqual(ck.snapshot_state(ROOT), self.target)
        return key

    def start_reader(self):
        key = self.seal()
        self.assertTrue(receipt.verify(DAY, 'true', key))
        self.visibility.assert_called_once_with(FULL)
        # A new worker only receives the full state, its index and the receipt.
        encrypted = SIDE.read_bytes()
        shutil.rmtree(OUT)
        put(SIDE, encrypted)
        (ROOT / NAME).unlink()
        ck.save_base_inventory(ROOT, INDEX)
        self.index_bytes = INDEX.read_bytes()
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        os.environ.update(GITHUB_RUN_ID='44', G11_RECEIPT_HIT='true', G11_RECEIPT_MATCHED=key)
        return key

    def later(self):
        tree = Path('later')
        shutil.copytree(ROOT, tree)
        advance(tree, 43)
        put(tree / NAME, evidence())
        put(tree / 'store/snapshots/predeadline/LOCK2.json', b'{}')
        return ck.delta_manifest(tree, self.base, FULL, self.base_hash)

    def test_exact_readback_then_restore_only_the_new_receipt(self):
        self.start_reader()
        receipt.restore(FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.target)
        self.assertEqual((ROOT / NAME).read_bytes(), evidence())
        self.assertEqual(INDEX.read_bytes(), self.index_bytes)
        self.assertEqual(ck.file_sha(CIPHER), self.base_hash)
        verified_publication(ROOT, DAY, AUTH['authority_sha256'],
                             datetime.fromisoformat(DAY + 'T12:15:00+09:00'))

    def test_later_cumulative_target_retains_the_receipt_and_physical_base(self):
        self.start_reader()
        manifest = self.later()
        receipt.restore(FULL, pending=True)
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        receipt.check_target(manifest)
        recovery._protected_base(manifest, AUTH)
        ck.write_delta(Path('later'), manifest, Path('later.tgz'))
        ck.apply_delta(Path('later.tgz'), ROOT, day=DAY, checkpoint_key=manifest['checkpoint_key'],
                       base_cipher=CIPHER)
        self.assertEqual(ck.snapshot_state(ROOT), manifest['target'])
        self.assertEqual((ROOT / NAME).read_bytes(), evidence())
        self.assertEqual(INDEX.read_bytes(), self.index_bytes)
        self.assertEqual(ck.file_sha(CIPHER), self.base_hash)

    def test_missing_or_replaced_receipt_cannot_be_lost_to_a_later_delta(self):
        self.start_reader()
        self.later()
        receipt.restore(FULL, pending=True)
        path = Path('later') / NAME
        for bad in (None, evidence(body=b'other')):
            with self.subTest(missing=bad is None):
                if bad is None:
                    path.unlink()
                else:
                    put(path, bad)
                manifest = ck.delta_manifest(Path('later'), self.base, FULL, self.base_hash)
                with self.assertRaises(REJECTED):
                    receipt.check_target(manifest)
                self.assertEqual(ck.snapshot_state(ROOT), self.base)

    def test_protected_files_in_a_later_delta_still_need_existing_guards(self):
        self.start_reader()
        self.later()
        receipt.restore(FULL, pending=True)
        for name in (MODEL, AM, LIVE, PRIOR):
            with self.subTest(name=name):
                path = Path('later') / name
                old = path.read_bytes()
                path.write_bytes(b'changed')
                manifest = ck.delta_manifest(Path('later'), self.base, FULL, self.base_hash)
                with self.assertRaises(REJECTED):
                    receipt.check_target(manifest)
                    recovery._protected_base(manifest, AUTH)
                self.assertEqual(ck.snapshot_state(ROOT), self.base)
                path.write_bytes(old)

    def test_verify_requires_exact_hit_and_readback(self):
        key = self.seal()
        for hit, matched in [('false', key), ('', key), ('true', key + '9'), ('true', ''),
                             ('true', key.replace(DAY, OTHER))]:
            with self.subTest(hit=hit, matched=matched), self.assertRaises(REJECTED):
                receipt.verify(DAY, hit, matched)
        with self.assertRaises(REJECTED):
            receipt.verify(OTHER, 'true', key)
        raw = SIDE.read_bytes()
        SIDE.write_bytes(raw[:-1])
        with self.assertRaises(REJECTED):
            receipt.verify(DAY, 'true', key)
        self.assertEqual(ck.snapshot_state(ROOT), self.target)

    def test_restore_requires_exact_full_and_side_keys(self):
        key = self.start_reader()
        for base, matched in [(FULL, key + '9'), (FULL.replace(DAY, OTHER), key),
                              (FULL.replace('-42-', '-41-'), key),
                              (FULL, key.replace('-1-checkpoint', '-2-checkpoint'))]:
            with self.subTest(base=base, matched=matched):
                with patch.dict(os.environ, {'G11_RECEIPT_MATCHED': matched}), self.assertRaises(REJECTED):
                    receipt.restore(base)
                self.assertEqual(ck.snapshot_state(ROOT), self.base)

    def test_other_attempts_and_legacy_checkpoints_do_not_install_any_receipt(self):
        self.start_reader()
        for other in (FULL.replace('-1-checkpoint', '-2-checkpoint'), FULL.removesuffix('-1-checkpoint'),
                      f'g11-state-v4-critical-{DAY}-42'):
            with self.subTest(other=other):
                receipt.restore(other)
                self.assertFalse(receipt.ROW.exists())
                self.assertEqual(ck.snapshot_state(ROOT), self.base)

    def test_wrong_context_is_ineligible(self):
        for variable, value in (('GITHUB_RUN_ID', '0'), ('GITHUB_RUN_ID', 'not-a-run'),
                                ('GITHUB_RUN_ATTEMPT', '2'), ('GITHUB_REF', 'refs/heads/other'),
                                ('GITHUB_REPOSITORY', 'other/project')):
            with self.subTest(variable=variable, value=value), patch.dict(os.environ, {variable: value}):
                with self.assertRaises(REJECTED):
                    receipt.prepare(DAY)
                self.assertFalse(BEFORE.exists())

    def test_unavailable_remote_base_disallows_omission(self):
        key = self.seal()
        self.visibility.side_effect = ValueError('missing remote base')
        with self.assertRaisesRegex(ValueError, 'missing remote base'):
            receipt.verify(DAY, 'true', key)
        self.visibility.assert_called_once_with(FULL)

    def test_previous_attempt_cannot_supply_a_new_proof(self):
        self.published()
        with patch.dict(os.environ, {'GITHUB_RUN_ID': '43'}), self.assertRaises(REJECTED):
            receipt.seal(DAY)

    def test_verify_refuses_local_changes_during_upload(self):
        key = self.seal()
        put(ROOT / AM, b'edited')
        with self.assertRaises(REJECTED):
            receipt.verify(DAY, 'true', key)
        self.visibility.assert_not_called()

    def test_unauthenticated_cipher_cannot_append_anything(self):
        self.start_reader()
        with patch.dict(os.environ, {'G11_PRIVATE_REPO_TOKEN': secrets.token_hex(24)}):
            with self.assertRaises(REJECTED):
                receipt.restore(FULL)
        for path in (CIPHER, SIDE, INDEX):
            with self.subTest(path=str(path)):
                raw = path.read_bytes()
                path.write_bytes(raw[:-1])
                with self.assertRaises(REJECTED):
                    receipt.restore(FULL)
                self.assertEqual(ck.snapshot_state(ROOT), self.base)
                path.write_bytes(raw)

    def test_missing_committed_receipt_and_ambiguous_history_fail_closed(self):
        job = {'name': 'LIVE-predeadline-' + DAY, 'run_id': 42, 'run_attempt': 1,
               'head_branch': 'main', 'workflow_name': 'runtime sync', 'status': 'completed',
               'steps': [{'name': 'Persist complete state before publication', 'conclusion': 'success'}]}
        ok = {'total_count': 1, 'jobs': [job]}
        final = {'name': 'Commit the verified additional LIVE receipt', 'conclusion': 'success'}
        seal = {'name': 'Seal the additional LIVE receipt', 'conclusion': 'success'}
        def history(**changes):
            return {'total_count': 1, 'jobs': [{**job, **changes}]}
        for result in [history(steps=job['steps'] + [seal, final]), history(steps=job['steps'] + [seal]),
                       history(steps=job['steps'] + [final, final]), history(run_id=41),
                       history(run_attempt=2), history(head_branch='other'), history(status='in_progress'),
                       {**ok, 'total_count': 2}, history(steps=[])]:
            with self.subTest(result=result), patch.object(receipt, 'api', return_value=result):
                with self.assertRaises(ValueError):
                    receipt.restore(FULL)
                self.assertEqual(ck.snapshot_state(ROOT), self.base)
        for result in (ok, history(steps=job['steps'] + [seal, {**final, 'conclusion': 'skipped'}])):
            with patch.object(receipt, 'api', return_value=result) as api:
                receipt.restore(FULL)
                api.assert_called_once_with('runs/42/attempts/1/jobs?per_page=100')
            self.assertEqual(ck.snapshot_state(ROOT), self.base)
            self.assertFalse(receipt.ROW.exists())

    def test_orphaned_receipt_cannot_demote_the_latest_full(self):
        side = {'key': 'g11-site-receipt-v1-' + FULL, 'ref': 'refs/heads/main'}
        rows = {'actions_caches': [side], 'total_count': 1}
        with patch.object(receipt, 'api', return_value=rows):
            for key in ('', FULL.replace('-42-', '-41-'), FULL.replace(DAY, OTHER),
                        f'g11-state-v4-critical-{DAY}-42'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    receipt.guard_latest(key)
            for key in [FULL, FULL.removesuffix('-1-checkpoint'), f'g11-state-v4-critical-{DAY}-43']:
                receipt.guard_latest(key)

    def test_conflicting_receipt_is_never_overwritten(self):
        self.start_reader()
        put(ROOT / NAME, b'conflict')
        changed = ck.snapshot_state(ROOT)
        with self.assertRaises(REJECTED):
            receipt.restore(FULL)
        self.assertEqual(ck.snapshot_state(ROOT), changed)


def refusal(change):
    def reject(self):
        self.published()
        change()
        with self.assertRaises(REJECTED):
            receipt.seal(DAY)
        self.assertFalse(SIDE.exists())
    return reject


BAD = {
    'missing_proof': PROOF.unlink, 'missing_acceptance': ACCEPTED.unlink,
    'missing_readback': READBACK.unlink, 'missing_snapshot': BEFORE.unlink,
    'missing_receipt': (ROOT / NAME).unlink, 'missing_model': (ROOT / MODEL).unlink,
    'missing_morning': (ROOT / AM).unlink, 'missing_live': (ROOT / LIVE).unlink,
    'missing_prior_receipt': (ROOT / PRIOR).unlink,
    'changed_cipher': lambda: CIPHER.write_bytes(b'other'),
    'changed_readback': lambda: READBACK.write_bytes(b'other'),
    'changed_acceptance': lambda: ACCEPTED.write_text('d' * 64 + '\n'),
    'wrong_run': lambda: advance(ROOT, 41),
    'receipt_permissions': lambda: (ROOT / NAME).chmod(0o644),
    'directory_permissions': lambda: (ROOT / 'store/empty').chmod(0o755),
    'extra_directory': lambda: (ROOT / 'store/extra').mkdir(),
    'empty_removed': (ROOT / 'store/empty').rmdir,
    'extra_file': lambda: put(ROOT / 'store/new', b'!'),
    'link': lambda: (ROOT / 'link').symlink_to('store/model.bin'),
    'extra_receipt': lambda: put(ROOT / (PREFIX + 'd'*64 + '.json'), evidence('d'*64)),
    'wrong_stage': lambda: put(ROOT / NAME, evidence(phase='MORNING')),
    'wrong_day': lambda: put(ROOT / NAME, evidence(operational_date_jst=OTHER)),
    'wrong_authority': lambda: put(ROOT / NAME, evidence(authority_sha256='d'*64)),
    'wrong_source': lambda: put(ROOT / NAME, evidence(runtime_source_sha='b'*40)),
    'wrong_ack': lambda: put(ROOT / NAME, evidence(ack='e'*64)),
    'wrong_get': lambda: put(ROOT / NAME, evidence(body=b'not saved')),
    'wrong_http': lambda: put(ROOT / NAME, evidence(http_success=False)),
    'wrong_status': lambda: put(ROOT / NAME, evidence(site_get_readback='FAIL')),
    'unknown_field': lambda: put(ROOT / NAME, evidence(extra=True)),
    'bad_self_hash': lambda: put(ROOT / NAME, evidence().replace(b'"receipt_sha256":"', b'"receipt_sha256":"7')),
    'noncanonical': lambda: put(ROOT / NAME, evidence() + b'\n'),
}
for label, path in [('model', MODEL), ('p3', P3), ('authority', OWNER), ('morning', AM),
                    ('live', LIVE), ('prior_receipt', PRIOR)]:
    BAD['changed_' + label] = lambda path=path: put(ROOT / path, b'changed')
for label, change in BAD.items():
    setattr(ReceiptTests, 'test_reject_' + label, refusal(change))


if __name__ == '__main__':
    unittest.main()
