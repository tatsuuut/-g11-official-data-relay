"""Synthetic-only LIVE receipt integration tests for Linux contract CI.

Use a fresh .relay-state directory per worker. Exercise the actual .tgz
extractor, reader, compact selection, inspection, replay and atomic apply.
No external requests or production inputs. The shared test fixture supplies
isolated environment variables and a disposable GPG home. Real GPG is required
in CI, and a storage stand-in for restricted local runners is reported.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import compact_publication_checkpoint_v1 as publication
import compact_runtime_recovery_v1 as recovery
import encrypt_runtime_state_v1 as ck
import live_receipt_v1 as side
import test_live_receipt_v1 as f
import p3_shared_state_v1 as shared
import test_p3_shared_state_v1 as p3

DAY, FULL, ROOT, OUT = f.DAY, f.FULL, f.ROOT, f.OUT
NEXT = '2026-12-29'
NEXT_LOCK = 'store/snapshots/predeadline/LOCK2.json'
AUTHENTICATED = OUT / 'authenticated-base.json'
CONFIRMED = 'g11-state-v4-confirmed-' + DAY + '-43'


def store_blob(source, destination):
    with ck.secret_pipe(publication.secret()) as fd:
        ck.encrypt_gzip_file(source, destination, fd)


class Integration(f.ReceiptTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print('OFFLINE_INTEGRATION_STORAGE=' + ('GPG' if cls.gpg else 'STAND_IN_FOR_GPG'), flush=True)

    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        super().setUp()
        if not self.gpg:
            self.enterContext(patch.object(recovery, '_decrypt',
                                          lambda dst: publication.decrypt(recovery.DELTA, dst)))
        self.committed = True

        def offline_api(path):
            if path.startswith('caches?'):
                rows = [{'key': side.PREFIX + FULL, 'ref': 'refs/heads/main'}]
                return {'actions_caches': rows, 'total_count': len(rows)}
            self.assertEqual(path, 'runs/42/attempts/1/jobs?per_page=100')
            steps = [{'name': 'Persist complete state before publication', 'conclusion': 'success'},
                     {'name': 'Seal the additional LIVE receipt', 'conclusion': 'success'},
                     {'name': side.COMMIT_STEP, 'conclusion': 'success' if self.committed else 'skipped'}]
            job = {'name': 'LIVE-predeadline-' + DAY, 'run_id': 42, 'run_attempt': 1,
                   'head_branch': 'main', 'workflow_name': 'runtime sync', 'status': 'completed',
                   'steps': steps}
            return {'jobs': [job], 'total_count': 1}

        self.api = self.enterContext(patch.object(side, 'api', side_effect=offline_api))
        # Ordinary tar data extraction creates directories under the reader's umask.
        (ROOT / 'store/empty').chmod(0o755)
        # Reuse the six numerical P3 synthetic files and the normal lock binding.
        shutil.rmtree(ROOT / p3.ROOT / DAY)
        current = p3.fixture(ROOT, DAY)
        p3.fixture(ROOT, f.OTHER)
        locks = {p.relative_to(ROOT / 'store').as_posix(): ck.file_sha(p)
                 for p in current.iterdir()}
        binding = f.signed({'schema': 'G11_DAILY_PHASE_AUTHORITY_BINDING_V1',
                            'executed': True, 'phase': 'MORNING', 'operational_date_jst': DAY,
                            'lock_files': locks, 'authority_sha256': f.AUTH['authority_sha256'],
                            'runtime_source_sha': f.AUTH['runtime_source_sha']}, 'binding_sha256')
        ck.atomic_json(ROOT / f.FOLDER / 'bindings/MORNING' / (binding['binding_sha256'] + '.json'), binding)
        self.env_file = Path.cwd() / 'reader.env'
        os.environ['GITHUB_ENV'] = str(self.env_file)

    def published(self):
        f.put(f.ACCEPTED, (f.ACK + '\n').encode())
        f.put(f.READBACK, f.GET)
        f.put(ROOT / f.NAME, f.evidence())
        self.target = ck.snapshot_state(ROOT)
        # Don't depend on the host's free space for these small synthetic files.
        with patch.object(shutil, 'disk_usage', return_value=SimpleNamespace(free=24 * 1024**3)):
            side.inspect_full(DAY)
        side.require_inspected(DAY)
        self.assertTrue(f.BEFORE.is_file())

    def archive(self):
        self.base = ck.snapshot_state(ROOT)
        side.record_modes(DAY)
        self.assertEqual(json.loads(side.MODES.read_bytes()),
                         {'full': FULL, 'directories': self.base['directories']})
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.package(Path('before.tgz'))
        store_blob(Path('before.tgz'), f.CIPHER)
        self.base_hash = ck.file_sha(f.CIPHER)
        f.put(f.PROOF, f'{self.base_hash}  {f.CIPHER}\n'.encode())

    def package(self, archive):
        work = archive.with_suffix('.staging')
        work.mkdir()
        prefix, tail, confirm = shared.plan(ROOT, DAY, work)
        subprocess.run(['tar', '-I', 'gzip -1', '-cf', str(archive), *prefix,
                        '-C', str(ROOT), '.', *tail], check=True, capture_output=True)
        confirm()

    def worker(self, *, delta=False, mutate=None, compare_ordinary=False):
        self.archive()
        key = self.seal()
        self.assertTrue(side.verify(DAY, 'true', key))
        self.visibility.assert_called_once_with(FULL)
        if compare_ordinary:
            # Independently reconstruct the ordinary full saves immediately
            # before and after delivery, with all tar and P3 mode handling.
            self.package(Path('after.tgz'))
            for stem in ('before', 'after'):
                publication.extract_complete_state(Path(stem + '.tgz'), Path(stem))
            self.base = ck.snapshot_state(Path('before'))
            self.target = ck.snapshot_state(Path('after'))
        receipt_data = f.SIDE.read_bytes()
        shutil.rmtree(OUT)
        f.put(f.SIDE, receipt_data)
        os.environ.update(GITHUB_RUN_ID='44', G11_RECEIPT_READER='1',
                          G11_RECEIPT_HIT='true', G11_RECEIPT_MATCHED=key, G11_RECEIPT_PENDING='')
        if delta:
            f.advance(ROOT, 43)
            f.put(ROOT / NEXT_LOCK, b'{"later":true}')
            if mutate:
                mutate()
            self.manifest = ck.delta_manifest(ROOT, self.base, FULL, self.base_hash)
            ck.write_delta(ROOT, self.manifest, 'next.tgz')
            store_blob(Path('next.tgz'), recovery.DELTA)
        ROOT.rename('discarded-producer')
        rows = [{'id': 43, 'key': CONFIRMED, 'ref': 'refs/heads/main',
                 'created_at': DAY + 'T04:00:00Z'}] if delta else []
        chosen = recovery.choose_delta_key(DAY, rows, FULL)
        self.assertEqual(chosen, CONFIRMED if delta else '')
        if chosen:
            proof = recovery.inspect_recovery(DAY, recovery.native_key(DAY, chosen), 'true', FULL)
            self.assertEqual(proof['base_key'], FULL)
            os.environ['G11_RECEIPT_PENDING'] = chosen
        self.assertFalse(ROOT.exists())

    def assert_retained(self):
        self.assertEqual(ck.file_sha(f.CIPHER), self.base_hash)
        self.assertEqual(json.loads(f.INDEX.read_bytes()),
                         {'schema': ck.DELTA_SCHEMA, 'inventory': self.base})
        saved = json.loads(AUTHENTICATED.read_bytes())
        self.assertEqual(saved['base_key'], FULL)
        self.assertEqual(saved['inventory_sha256'], publication.digest(self.base))
        self.assertEqual(saved['cipher_sha256'], self.base_hash)
        for name in (f.PRIOR, f.P3, f.OWNER, f.AM, f.LIVE, f.MODEL):
            self.assertEqual(ck.file_sha(ROOT / name), self.base['files'][name]['sha256'])

    def pending(self, mutate=None):
        self.worker(delta=True, mutate=mutate)
        publication.restore(DAY, FULL)
        self.assert_retained()
        self.assertTrue(side.ROW.is_file())
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.assertFalse((ROOT / f.NAME).exists())
        # Emulate the next workflow step starting with GITHUB_ENV only.
        os.environ.pop('G11_RECEIPT_EVIDENCE', None)
        self.assertEqual(self.env_file.read_text(), 'G11_RECEIPT_EVIDENCE=' + ck.file_sha(side.ROW) + '\n')
        name, value = self.env_file.read_text().strip().split('=', 1)
        os.environ[name] = value
        for key in ('G11_RECEIPT_READER', 'G11_RECEIPT_HIT', 'G11_RECEIPT_PENDING',
                    'G11_RECEIPT_MATCHED'):
            os.environ.pop(key, None)

    def reject_replay(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            recovery.replay(DAY, FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.assertFalse((ROOT / NEXT_LOCK).exists())
        self.assert_retained()

    def next_proof(self):
        inventory = json.loads(f.INDEX.read_bytes())['inventory']
        manifest = ck.delta_manifest(ROOT, inventory, FULL, self.base_hash)
        archive = Path('fresh.tgz')
        ck.write_delta(ROOT, manifest, archive)
        store_blob(archive, recovery.DELTA)
        ready = {**manifest, 'cipher_sha256': ck.file_sha(recovery.DELTA)}
        manifest = ck.inspect_delta(archive, day=DAY, checkpoint_key=manifest['checkpoint_key'])
        proof = publication.verify_manifest(manifest, archive, root=ROOT, cipher=f.CIPHER,
                                            ready=ready, base=json.loads(AUTHENTICATED.read_bytes()),
                                            result=json.loads((ROOT / 'relay-state.json').read_bytes()))
        self.assertEqual(proof['target_inventory_sha256'], publication.digest(ck.snapshot_state(ROOT)))
        return manifest

    def test_receipt_only_then_next_cumulative_save(self):
        self.worker()
        publication.restore(DAY, FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.target)
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assert_retained()
        f.advance(ROOT, 44)
        new = self.next_proof()
        self.assertIn(f.NAME, new['changed'])
        self.assertEqual(new['base'], self.base)

    def test_next_proof_rejects_silent_receipt_removal(self):
        self.worker()
        publication.restore(DAY, FULL)
        f.advance(ROOT, 44)
        (ROOT / f.NAME).unlink()
        with self.assertRaisesRegex(ValueError, 'REPLAY_REMOVED_RECEIPT'):
            self.next_proof()

    def test_orphan_receipt_cannot_restore_without_full(self):
        self.worker()
        f.CIPHER.unlink()
        with self.assertRaisesRegex(ValueError, 'ORPHANED_RECEIPT'):
            publication.restore(DAY, '')
        self.assertFalse(any(ROOT.iterdir()))
        self.assertFalse(AUTHENTICATED.exists())

    def test_previously_confirmed_cumulative_replay(self):
        self.pending()
        proof = recovery.replay(DAY, FULL)
        self.assertEqual(proof['run_id'], '43')
        self.assertEqual(ck.snapshot_state(ROOT), self.manifest['target'])
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assertEqual((ROOT / NEXT_LOCK).read_bytes(), b'{"later":true}')
        self.assert_retained()
        f.advance(ROOT, 44)
        new = self.next_proof()
        self.assertEqual(new['changed'], sorted((f.NAME, NEXT_LOCK, 'relay-state.json')))

    def test_removed_receipt_in_cumulative_replay(self):
        self.pending(lambda: (ROOT / f.NAME).unlink())
        self.reject_replay('REPLAY_REMOVED_RECEIPT')

    def test_replaced_receipt_in_cumulative_replay(self):
        self.pending(lambda: f.put(ROOT / f.NAME, f.evidence(body=b'wrong')))
        self.reject_replay('REPLAY_REMOVED_RECEIPT')

    def test_existing_lock_cannot_be_replaced(self):
        self.pending(lambda: f.put(ROOT / f.LIVE, b'changed'))
        self.reject_replay('PROTECTED_BASE_CHANGED')

    def test_binding_protects_p3_numeric_files(self):
        self.pending(lambda: f.put(ROOT / f.P3, b'changed'))
        self.reject_replay('PROTECTED_BASE_CHANGED')

    def test_empty_disk_precludes_receipt_but_preserves_base(self):
        self.archive()
        with patch.object(shutil, 'disk_usage', return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(ValueError, 'SPACE'):
                side.inspect_full(DAY)
        self.assertFalse(f.BEFORE.exists())
        self.assertFalse(f.SIDE.exists())
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.assertEqual(ck.file_sha(f.CIPHER), self.base_hash)

    def test_corrupt_delta_after_initial_inspection(self):
        self.pending()
        recovery.DELTA.write_bytes(recovery.DELTA.read_bytes()[:-1])
        self.reject_replay('REPLAY_BINDING')

    def test_missing_row_between_restore_and_replay(self):
        self.pending(lambda: (ROOT / f.NAME).unlink())
        side.ROW.unlink()
        self.reject_replay('RECEIPT')

    def test_substituted_row_between_restore_and_replay(self):
        self.pending(lambda: (ROOT / f.NAME).unlink())
        marker = json.loads(side.ROW.read_bytes())
        marker.update(name=f.PRIOR, row=self.base['files'][f.PRIOR])
        ck.atomic_json(side.ROW, marker)
        self.reject_replay('RECOVERY_EVIDENCE')

    def test_damaged_receipt_blob(self):
        self.worker()
        f.SIDE.write_bytes(f.SIDE.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'AUTHENTICATION|unrecognized local fixture|BLOB'):
            publication.restore(DAY, FULL)
        self.assertFalse((ROOT / f.NAME).exists())

    def test_missing_committed_receipt(self):
        self.worker()
        os.environ.update(G11_RECEIPT_HIT='', G11_RECEIPT_MATCHED='')
        f.SIDE.unlink()
        with self.assertRaisesRegex(ValueError, 'G11_LIVE_RECEIPT_MISSING'):
            publication.restore(DAY, FULL)
        self.assertFalse((ROOT / f.NAME).exists())

    def test_legacy_no_committed_receipt(self):
        self.worker()
        os.environ.update(G11_RECEIPT_HIT='', G11_RECEIPT_MATCHED='')
        self.committed = False
        f.SIDE.unlink()
        publication.restore(DAY, FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.assert_retained()

    def test_uncommitted_receipt_is_ignored_even_on_exact_hit(self):
        self.worker()
        self.committed = False
        publication.restore(DAY, FULL)
        self.assertEqual(ck.snapshot_state(ROOT), self.base)
        self.assert_retained()
        self.assertFalse(side.ROW.exists())
        self.assertFalse(self.env_file.exists())

    def test_rollover_preserves_delivery_before_resetting_snapshots(self):
        self.worker()
        publication.restore(NEXT, FULL)
        state = json.loads((ROOT / 'relay-state.json').read_bytes())
        self.assertEqual(state['OPERATIONAL_DATE_JST'], NEXT)
        self.assertIs(state['MORNING_COMPLETE'], False)
        self.assertFalse(AUTHENTICATED.exists())
        self.assertFalse((ROOT / 'store/snapshots').exists())
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assertEqual((ROOT / f.PRIOR).read_bytes(), f.evidence(f.FIRST, b'first'))
        self.assertEqual(ck.file_sha(ROOT / f.P3), self.base['files'][f.P3]['sha256'])
        self.assertEqual(ck.file_sha(f.CIPHER), self.base_hash)

    def test_unchanged_private_directory_matches_ordinary_full_extraction(self):
        (ROOT / 'store/empty').chmod(0o700)
        self.worker(compare_ordinary=True)
        self.assertEqual((Path('discarded-producer') / 'store/empty').stat().st_mode & 0o777, 0o700)
        publication.restore(DAY, FULL)
        self.assertEqual(self.base['directories']['store/empty'], 0o755)
        self.assertEqual(ck.snapshot_state(ROOT), self.target)
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assert_retained()
        print('UNCHANGED_PRIVATE_MODE=IDENTICAL_TO_NORMAL_FULL_RESTORE')

    def test_delivery_mode_change_hidden_by_tar_filter_rejects_omission(self):
        (ROOT / 'store/empty').chmod(0o700)
        self.archive()
        (ROOT / 'store/empty').chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'MODE|PERMISSION|NOT_RECEIPT_ONLY'):
            self.seal()
        self.assertFalse(f.SIDE.exists())
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assertEqual(ck.file_sha(f.CIPHER), self.base_hash)
        print('HIDDEN_MODE_CHANGE=REJECTED_BEFORE_UPLOAD')

    def test_missing_mode_evidence_never_permits_omission(self):
        self.archive()
        side.MODES.unlink()
        with self.assertRaisesRegex(ValueError, 'MODES'):
            self.seal()
        self.assertFalse(f.SIDE.exists())
        self.assertEqual((ROOT / f.NAME).read_bytes(), f.evidence())
        self.assertEqual(ck.file_sha(f.CIPHER), self.base_hash)

    def test_prior_runs_modes_cannot_authorize_omission(self):
        self.archive()
        with patch.dict(os.environ, {'GITHUB_RUN_ID': '41'}):
            side.record_modes(DAY)
        with self.assertRaisesRegex(ValueError, 'MODES'):
            self.seal()
        self.assertFalse(f.SIDE.exists())

    def test_incomplete_directory_record_cannot_authorize_omission(self):
        self.archive()
        record = json.loads(side.MODES.read_bytes())
        del record['directories']['store/empty']
        ck.atomic_json(side.MODES, record)
        with self.assertRaisesRegex(ValueError, 'MODES'):
            self.seal()
        self.assertFalse(f.SIDE.exists())

    def test_nonportable_regular_file_permissions_disqualify_omission(self):
        for mode in (0o400, 0o664, 0o611, 0o777):
            with self.subTest(mode=oct(mode)):
                (ROOT / f.MODEL).chmod(mode)
                with self.assertRaisesRegex(ValueError, 'FILE_MODE'):
                    side.record_modes(DAY)
                self.assertFalse(side.MODES.exists())

    def test_mode_change_after_upload_rejects_confirmation(self):
        (ROOT / 'store/empty').chmod(0o700)
        self.archive()
        key = self.seal()
        (ROOT / 'store/empty').chmod(0o755)
        with self.assertRaises(ValueError):
            side.verify(DAY, 'true', key)
        self.visibility.assert_not_called()

    def test_inspection_cannot_be_reused_with_another_cipher_or_inventory(self):
        self.archive()
        self.published()
        for path in [side.BEFORE, f.PROOF, side.INSPECTED]:
            original = path.read_bytes()
            path.write_bytes(b'{}')
            with self.assertRaises((ValueError, KeyError)):
                side.require_inspected(DAY)
            path.write_bytes(original)
        with patch.dict(os.environ, {'GITHUB_RUN_ID': '43'}), self.assertRaises(ValueError):
            side.require_inspected(DAY)

    def test_real_bounded_inspection_receives_only_a_passphrase_descriptor(self):
        if not self.gpg:
            self.skipTest('agent unavailable locally, real encryption required by CI')
        self.archive()
        secret = publication.secret()
        env = {k: os.environ[k] for k in ('PATH', 'HOME', 'RUNNER_TEMP', 'GITHUB_REPOSITORY',
               'GITHUB_REF', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT')}
        with ck.secret_pipe(secret) as fd, patch.dict(os.environ, env, clear=True), \
                patch.object(shutil, 'disk_usage', return_value=SimpleNamespace(free=24 * 1024**3)):
            side.inspect_full(DAY, fd=os.dup(fd))
            side.require_inspected(DAY)
        self.assertEqual(json.loads(side.BEFORE.read_bytes())['inventory'], self.base)

    def test_historical_request_ignores_only_future_day_sidecars(self):
        with patch.dict(os.environ, {'G11_RECEIPT_DAY': f.OTHER}):
            side.guard_latest(FULL.replace(DAY, f.OTHER))
        with patch.dict(os.environ, {'G11_RECEIPT_DAY': DAY}), self.assertRaises(ValueError):
            side.guard_latest(FULL.replace(DAY, f.OTHER))

    def test_morning_legacy_checkpoint_is_newer_than_prior_day(self):
        side.guard_latest('g11-state-v3-' + NEXT + '-44')
        with self.assertRaises(ValueError):
            side.guard_latest('g11-state-v3-' + DAY + '-39')


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Integration(name) for name in sorted(Integration.__dict__)
                              if name.startswith('test_'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
