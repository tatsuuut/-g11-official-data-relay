"""Exercise complete compact proof, fail-closed fallback and LIVE scheduling."""
import copy
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import compact_publication_checkpoint_v1 as proof
import encrypt_runtime_state_v1 as checkpoint

ROOT = Path(__file__).resolve().parents[1]
ACTION = (ROOT / '.github/actions/g11-publication-checkpoint/action.yml').read_text()
WORKFLOW = (ROOT / '.github/workflows/g11-free-runner.yml').read_text()
DAY = datetime.now(proof.JST).date().isoformat()


def step(name, source=ACTION):
    return source.split('- name: ' + name + '\n', 1)[1].split('- name:', 1)[0]


def local_agent_socket_denied(home):
    """Recognize only the executor's explicit socket prohibition, never CI."""
    if os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS') == '1':
        return False
    import errno
    import socket
    path = Path(home)/'capability-probe.sock'
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.bind(str(path))
    except OSError as error:
        return error.errno in (errno.EPERM, errno.EACCES)
    finally:
        path.unlink(missing_ok=True)
    return False


class FullDeliveryReuseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        previous = Path.cwd()
        os.chdir(folder.name)
        self.addCleanup(os.chdir, previous)
        self.state = Path('.relay-state')
        self.state.mkdir()
        self.lock = self.state / 'saved-lock'
        self.lock.write_bytes(b'initial')
        self.cipher = Path('.relay-cache/state.tgz.gpg')
        self.cipher.parent.mkdir()
        proof.OUT.mkdir()
        self.checksum = proof.OUT / 'publication-state.sha256'
        environ = patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/main',
            'GITHUB_RUN_ID': '43', 'GITHUB_RUN_ATTEMPT': '1', 'G11_PRIVATE_REPO_TOKEN': 'test',
            'GITHUB_REPOSITORY': 'tatsuuut/-g11-official-data-relay'})
        environ.start()
        self.addCleanup(environ.stop)
        encrypt = patch.object(checkpoint, 'encrypt', side_effect=self.seal)
        self.encrypt = encrypt.start()
        self.addCleanup(encrypt.stop)

    def seal(self, root, cipher, *, passphrase_fd):
        self.assertEqual(os.read(passphrase_fd, 100), b'test\n')
        cipher.write_bytes(b'complete fixture archive:' + self.lock.read_bytes())

    def prepare(self, reuse='true'):
        proof.full_checkpoint('full', DAY, reuse)
        self.checksum.write_text(f'{checkpoint.file_sha(self.cipher)}  {self.cipher}\n')

    def test_verified_same_day_uses_identical_remote_bytes(self):
        self.prepare()
        original = self.cipher.read_bytes()
        # The exact remote cache readback restores the bytes onto a new inode.
        self.cipher.unlink()
        self.cipher.write_bytes(original)
        proof.full_checkpoint('delivery', DAY, 'true')
        self.assertEqual(self.encrypt.call_count, 1)
        self.assertEqual(self.cipher.read_bytes(), original)

    def test_changed_lock_same_size_and_restored_mtime_cannot_reuse(self):
        self.prepare()
        old = self.lock.stat()
        self.lock.write_bytes(b'changed')
        os.utime(self.lock, ns=(old.st_atime_ns, old.st_mtime_ns))
        proof.full_checkpoint('delivery', DAY, 'true')
        self.assertEqual(self.encrypt.call_count, 2)
        self.assertIn(b'changed', self.cipher.read_bytes())

    def test_topology_mode_checksum_cipher_and_scope_fail_closed(self):
        empty = self.state / 'empty'
        empty.mkdir()
        for change in (lambda: empty.chmod(0o701), lambda: empty.rename(self.state/'moved'),
                       lambda: self.checksum.unlink(), lambda: self.cipher.write_bytes(b'bad'),
                       lambda: os.environ.update(GITHUB_RUN_ID='44')):
            with self.subTest(change=change):
                self.prepare()
                before = self.encrypt.call_count
                change()
                proof.full_checkpoint('delivery', DAY, 'true')
                self.assertEqual(self.encrypt.call_count, before + 1)

    def test_other_lane_missing_readback_retries_and_other_days_encrypt(self):
        for first, second, scope in [('false', 'true', {}), ('true', 'false', {}),
                                      ('true', 'true', {'GITHUB_RUN_ATTEMPT': '2'}),
                                      ('true', 'true', {'GITHUB_REF': 'refs/heads/feature'})]:
            with self.subTest(first=first, second=second, scope=scope):
                (proof.OUT/'full-delivery-candidate.json').unlink(missing_ok=True)
                self.prepare(first)
                before = self.encrypt.call_count
                with patch.dict(os.environ, scope):
                    proof.full_checkpoint('delivery', DAY, second)
                self.assertEqual(self.encrypt.call_count, before + 1)
        self.prepare()
        before = self.encrypt.call_count
        proof.full_checkpoint('delivery', '2020-01-01', 'true')
        self.assertEqual(self.encrypt.call_count, before + 1)

    def test_workflow_requires_full_readback_before_final_cache_save(self):
        initial = step('Encrypt changed state before persistence', WORKFLOW)
        self.assertIn("steps.fast-lane.outputs.enabled=='true'&&steps.research-isolation.outputs.active=='true'", initial)
        tail = step('Persist delivery receipts', WORKFLOW)
        self.assertIn("steps.publication-state-verified.outputs.full-ready=='true'", tail)
        for writer in ('critical-retry', 'publish', 'deme-live'):
            self.assertIn("steps." + writer + ".outcome=='skipped'", tail)
        self.assertIn('checkpoint_authority_eligibility_v1.py', tail)
        self.assertIn("steps.delivery-state.outputs.ready=='true'", step('Save state', WORKFLOW))
        self.assertIn('state.tgz.gpg', step('Save state', WORKFLOW))


class CompletePublicationProofTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.environ = patch.dict(os.environ, {'GITHUB_RUN_ID': '43',
            'GITHUB_REPOSITORY': 'tatsuuut/-g11-official-data-relay',
            'GITHUB_OUTPUT': str(self.root / 'output'), 'G11_PRIVATE_REPO_TOKEN': 'synthetic',
            'RUNNER_TEMP': str(self.root), 'GNUPGHOME': str(self.root / 'gnupg')})
        self.environ.start()
        self.addCleanup(self.environ.stop)
        (self.root / 'gnupg').mkdir(mode=0o700)
        if shutil.which('gpgconf'):
            self.addCleanup(lambda: subprocess.run(['gpgconf', '--homedir', str(self.root / 'gnupg'),
                '--kill', 'gpg-agent'], capture_output=True, check=False, timeout=10))
        self.out = self.root / '.relay-output'
        self.out.mkdir()
        (self.root / '.relay-cache').mkdir()
        self.cipher = self.root / '.relay-cache/state.tgz.gpg'
        self.cipher.write_bytes(b'authenticated complete base ciphertext')
        self.base = self.root / 'base'
        self.base.mkdir()
        owner = {'immutable': True, 'operational_date_jst': DAY,
                 'authority_sha256': 'a' * 64, 'runtime_source_sha': 'b' * 40}
        data = {'relay-state.json': json.dumps({'OPERATIONAL_DATE_JST': DAY,
                    'MORNING_COMPLETE': True}).encode(),
                'daily-runtime/' + DAY + '/authority.json': json.dumps(owner).encode(),
                'store/prior-lock': b'immutable original LOCK',
                'store/odds': b'old odds', 'store/removed': b'old temporary observation',
                'models/static.bin': b'unchanged complete frozen model' * 1000}
        for name, value in data.items():
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        (self.base / 'empty-history').mkdir()
        self.base_key = 'g11-state-v4-published-' + DAY + '-42-1-checkpoint'
        self.key = 'g11-state-v4-critical-' + DAY + '-43'
        checkpoint.save_base_inventory(self.base, self.out / 'base-inventory.json')
        proof.retain_base(self.base, self.cipher, self.base_key, DAY)
        self.target = self.root / '.relay-state'
        shutil.copytree(self.base, self.target)
        (self.target / 'store/removed').unlink()
        (self.target / 'new-empty-history').mkdir()
        (self.target / 'store/odds').write_bytes(b'new timely original odds')
        (self.target / 'store/new-lock').write_bytes(b'new immutable timely LOCK')
        gate = {'SCHEMA': 'G11_PREDEADLINE_CRITICAL_CHECKPOINT_V1',
            'OPERATIONAL_DATE': DAY, 'LAST_CRITICAL_RUN_ID': '43',
            'CRITICAL_CHECKPOINT_STATUS': 'PASS', 'POST_DEADLINE_GENERATION': 0,
            'LAST_TIMELY_SOURCE_COUNT': 2, 'AUTHORITY_SHA256': 'a' * 64,
            'RUNTIME_SOURCE_SHA': 'b' * 40}
        metadata = {'OPERATIONAL_DATE_JST': DAY, 'MORNING_COMPLETE': True, 'CRITICAL': gate}
        (self.target / 'relay-state.json').write_text(json.dumps(metadata))
        (self.out / 'result.json').write_text(json.dumps({
            'OPERATIONAL_DATE_JST': DAY, 'CRITICAL': gate}))
        self.before = checkpoint.snapshot_state(self.base)
        self.manifest = checkpoint.delta_manifest(self.target, self.before, self.base_key,
                                                 checkpoint.file_sha(self.cipher))
        self.archive = self.out / 'remote-readback.tgz'
        checkpoint.write_delta(self.target, self.manifest, self.archive)
        self.delta = self.out / 'early-delta.tgz.gpg'
        self.delta.write_bytes(b'authenticated remote compact readback ciphertext')
        self.ready = {name: self.manifest[name] for name in
                      ('day', 'run_id', 'checkpoint_key', 'delta_key', 'base_key')}
        self.ready['cipher_sha256'] = checkpoint.file_sha(self.delta)
        checkpoint.atomic_json(self.out / 'early-delta-ready.json', self.ready)

    def verify(self, hit='true'):
        # Authentication is covered separately with real GPG. These cases isolate
        # every manifest/inventory/remote dependency gate after authentication.
        with patch.object(proof, 'decrypt', side_effect=lambda _, path:
                          shutil.copyfile(self.archive, path)), \
                patch.object(proof, 'require_remote_base') as remote:
            proof.verify(self.key, hit)
            remote.assert_called_once_with(self.base_key)

    def test_readback_proves_complete_reconstruction_without_mutating_any_state(self):
        target = checkpoint.snapshot_state(self.target)
        self.verify()
        receipt = json.loads((self.out / 'compact-publication-proof.json').read_bytes())
        self.assertEqual(receipt['schema'], proof.PROOF_SCHEMA)
        self.assertEqual(receipt['target_inventory_sha256'], proof.digest(target))
        self.assertEqual(receipt['base_cipher_sha256'], checkpoint.file_sha(self.cipher))
        self.assertEqual((self.root / 'output').read_text(), 'ready=true\n')
        self.assertEqual(checkpoint.snapshot_state(self.target), target)
        self.assertEqual(checkpoint.snapshot_state(self.base), self.before)
        reconstructed = self.root / 'reconstructed'
        shutil.copytree(self.base, reconstructed)
        checkpoint.apply_delta(self.archive, reconstructed, day=DAY,
                               checkpoint_key=self.key, base_cipher=self.cipher)
        self.assertEqual(checkpoint.snapshot_state(reconstructed), target)

    def test_missing_remote_exact_readback_cannot_use_local_bytes_or_stale_proof(self):
        (self.out / 'compact-publication-proof.json').write_text('stale proof')
        with self.assertRaisesRegex(ValueError, 'EXACT_READBACK'):
            self.verify('false')
        self.assertFalse((self.out / 'compact-publication-proof.json').exists())
        self.assertFalse((self.root / 'output').exists())

    def test_corrupt_cipher_or_wrong_run_cannot_open_gate(self):
        original = self.delta.read_bytes()
        self.delta.write_bytes(original + b'corrupt')
        with self.assertRaisesRegex(ValueError, 'CURRENT_READY'):
            self.verify()
        self.delta.write_bytes(original)
        with patch.dict(os.environ, {'GITHUB_RUN_ID': '44'}), \
                self.assertRaisesRegex(ValueError, 'CURRENT_READY'):
            self.verify()
        self.assertFalse((self.root / 'output').exists())

    def test_wrong_base_cipher_index_and_target_file_each_fail_closed(self):
        for kind in ('cipher', 'index', 'model', 'lock', 'directory'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                backup = Path(folder) / 'backup'
                shutil.copytree(self.root, backup)
                if kind == 'cipher':
                    self.cipher.write_bytes(b'wrong full base')
                elif kind == 'index':
                    index = json.loads((self.out / 'base-inventory.json').read_bytes())
                    index['inventory']['files']['store/prior-lock']['sha256'] = 'c' * 64
                    (self.out / 'base-inventory.json').write_text(json.dumps(index))
                elif kind == 'directory':
                    (self.target / 'new-empty-history').rmdir()
                else:
                    name = 'models/static.bin' if kind == 'model' else 'store/prior-lock'
                    (self.target / name).write_bytes(b'modified original')
                with self.assertRaises(ValueError):
                    self.verify()
                for path in self.root.iterdir():
                    if path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
                shutil.copytree(backup, self.root, dirs_exist_ok=True)
        self.assertFalse((self.root / 'output').exists())

    def test_authenticated_replacement_payload_must_match_its_full_inventory_hash(self):
        with tarfile.open(self.archive, 'r:gz') as source:
            items = [(copy.copy(member), source.extractfile(member).read())
                     for member in source.getmembers()]
        member, raw = items[-1]
        items[-1] = member, b'x' * len(raw)
        with tarfile.open(self.archive, 'w:gz') as destination:
            for member, raw in items:
                destination.addfile(member, io.BytesIO(raw))
        with self.assertRaisesRegex(ValueError, 'REPLACEMENT_BYTES'):
            self.verify()
        self.assertFalse((self.root / 'output').exists())

    def test_remote_base_requires_exact_key_and_main_ref(self):
        valid = {'key': self.base_key, 'ref': 'refs/heads/main'}
        proof.require_remote_base(self.base_key, query=lambda _: {'actions_caches': [valid]})
        for rows in ([], [dict(valid, key=self.base_key + '-prefix')],
                     [dict(valid, ref='refs/heads/other')]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, 'REMOTE_BASE_MISSING'):
                proof.require_remote_base(self.base_key, query=lambda _: {'actions_caches': rows})
        with patch.object(proof.subprocess, 'run', side_effect=subprocess.TimeoutExpired('gh', 12)), \
                self.assertRaises(subprocess.TimeoutExpired):
            proof.require_remote_base(self.base_key)

    def test_missing_base_after_delta_readback_never_creates_a_publication_proof(self):
        with patch.object(proof, 'decrypt', side_effect=lambda _, path:
                          shutil.copyfile(self.archive, path)), \
                patch.object(proof, 'require_remote_base',
                             side_effect=ValueError('G11_COMPACT_PUBLICATION_REMOTE_BASE_MISSING')), \
                self.assertRaisesRegex(ValueError, 'REMOTE_BASE_MISSING'):
            proof.verify(self.key, 'true')
        self.assertFalse((self.out / 'compact-publication-proof.json').exists())
        self.assertFalse((self.root / 'output').exists())

    @unittest.skipUnless(shutil.which('gpg') or os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS') == '1',
                         'GPG is required')
    def test_real_authenticated_delta_roundtrip_opens_the_same_complete_gate(self):
        if local_agent_socket_denied(os.environ['GNUPGHOME']):
            self.skipTest('This executor prohibits local agent sockets; CI requires the real roundtrip')
        # Probe the real foreground operation. Capturing a daemon's inherited
        # stderr can keep communicate() open after its launcher has exited.
        probe = subprocess.run(['gpg', '--homedir', os.environ['GNUPGHOME'],
            '--batch', '--yes', '--pinentry-mode', 'loopback', '--passphrase-fd', '0',
            '--symmetric', '--cipher-algo', 'AES256', '--output', str(self.out/'probe.gpg'),
            str(self.archive)], input='synthetic\n', capture_output=True, text=True,
            check=False, timeout=30)
        if (probe.returncode and 'Operation not permitted' in probe.stderr
                and os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS') != '1'):
            self.skipTest('This executor prohibits the local GPG agent socket; CI requires the real roundtrip')
        self.assertEqual(probe.returncode, 0, probe.stderr)
        with checkpoint.secret_pipe(b'synthetic\n') as fd:
            checkpoint.encrypt_gzip_file(self.archive, self.delta, fd)
        self.ready['cipher_sha256'] = checkpoint.file_sha(self.delta)
        (self.out / 'early-delta-ready.json').write_bytes(checkpoint.canonical(self.ready))
        with patch.object(proof, 'require_remote_base'):
            proof.verify(self.key, 'true')
        self.assertEqual((self.root / 'output').read_text(), 'ready=true\n')


class CompleteRestoreEquivalenceTests(unittest.TestCase):
    def test_inventory_keeps_nested_paths_modes_and_empty_dirs_and_rejects_links(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            nested = root / '履歴'
            empty = nested / '.empty'
            empty.mkdir(parents=True)
            empty.chmod(0o750)
            file = nested / '.saved'
            file.write_bytes(b'lock')
            file.chmod(0o640)
            inventory = checkpoint.snapshot_state(root)
            self.assertEqual(inventory['files'], {'履歴/.saved': {
                'sha256': hashlib.sha256(b'lock').hexdigest(), 'size': 4, 'mode': 0o640}})
            self.assertEqual(inventory['directories'],
                             {'履歴': nested.stat().st_mode & 0o7777, '履歴/.empty': 0o750})
            (root / 'alias').symlink_to(nested, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'FILE_TYPE'):
                checkpoint.snapshot_state(root)

    def exercise(self, same_day):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source'
            source.mkdir()
            prior = DAY if same_day else '2026-11-26'
            metadata = {'OPERATIONAL_DATE_JST': prior, 'MORNING_COMPLETE': True,
                        'EXISTING': 'retained byte for byte'}
            data = {'relay-state.json': json.dumps(metadata).encode(),
                    'store/manifest.json': b'old manifest', 'store/snapshots/old': b'saved source',
                    'store/models/frozen': b'complete model', 'store/history/old': b'complete history',
                    'rescue/old': b'rescue state',
                    'daily-runtime/' + prior + '/authority.json': json.dumps({
                        'immutable': True, 'operational_date_jst': prior,
                        'authority_sha256': 'a' * 64, 'runtime_source_sha': 'b' * 40}).encode()}
            for name, raw in data.items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            archive = root / 'complete.tgz'
            with tarfile.open(archive, 'w:gz') as stream:
                stream.add(source, arcname='.')
            (root / '.relay-cache').mkdir()
            (root / '.relay-cache/state.tgz.gpg').write_bytes(b'authenticated full ciphertext')
            previous = Path.cwd()
            try:
                os.chdir(root)
                with patch.dict(os.environ, {'RUNNER_TEMP': str(root)}), \
                        patch.object(proof, 'decrypt', side_effect=lambda _, path: shutil.copyfile(archive, path)):
                    proof.restore(DAY, 'g11-state-v4-published-' + prior + '-42-1-checkpoint')
                restored = root / '.relay-state'
                if same_day:
                    self.assertEqual(checkpoint.snapshot_state(restored), checkpoint.snapshot_state(source))
                    receipt = json.loads((root / '.relay-output/authenticated-base.json').read_bytes())
                    self.assertEqual(receipt['inventory_sha256'], proof.digest(checkpoint.snapshot_state(source)))
                else:
                    self.assertEqual(json.loads((restored / 'relay-state.json').read_bytes()), {
                        'SCHEMA': 'G11_PRIVATE_PUBLIC_RELAY_STATE_V1', 'OPERATIONAL_DATE_JST': DAY,
                        'MORNING_COMPLETE': False, 'LAST_PHASE': None, 'LAST_STORE_SHA256': None,
                        'LAST_PUBLISHED_FEED_SHA256': None})
                    self.assertFalse((restored / 'store/snapshots').exists())
                    self.assertFalse((restored / 'store/manifest.json').exists())
                    self.assertFalse((restored / 'rescue').exists())
                    self.assertEqual((restored / 'store/models/frozen').read_bytes(), b'complete model')
                    self.assertEqual((restored / 'store/history/old').read_bytes(), b'complete history')
                    self.assertFalse((root / '.relay-output/authenticated-base.json').exists())
            finally:
                os.chdir(previous)

    def test_complete_same_day_restore_retains_every_byte_and_records_authenticated_base(self):
        self.exercise(True)

    def test_existing_cross_day_reset_retains_history_and_models_without_compact_admission(self):
        self.exercise(False)


class WorkflowIntegrationTests(unittest.TestCase):
    def test_complete_proof_is_opt_in_and_default_full_gate_is_retained(self):
        self.assertIn("default: 'false'", ACTION.split('  allow-compact:\n', 1)[1].split('outputs:', 1)[0])
        gate = step('Verify complete compact publication reconstruction')
        self.assertIn("inputs.allow-compact == 'true'", gate)
        self.assertIn("steps.compact-readback.outputs.cache-hit == 'true'", gate)
        self.assertIn('continue-on-error: true', gate)
        self.assertIn('compact_publication_checkpoint_v1.py verify', gate)
        for name in ('Encrypt the complete state before full backup and canonical publication',
                     'Record encrypted publication checkpoint digest',
                     'Save complete encrypted state before publication',
                     'Read back complete encrypted publication checkpoint',
                     'Verify encrypted publication checkpoint bytes'):
            self.assertIn("steps.compact-verified.outputs.ready != 'true'", step(name))
        self.assertIn('value: ${{ steps.compact-verified.outputs.ready || steps.verified.outputs.ready }}', ACTION)
        self.assertIn('  full-ready:', ACTION)

    def test_fast_scope_requires_frozen_isolated_predeadline_and_full_backup_still_follows(self):
        save = step('Save early encrypted critical checkpoint', WORKFLOW)
        expression = re.search(r'allow-compact: \$\{\{(.+)\}\}', save)[1]
        for frozen in ('true', 'false'):
            for isolated in ('true', 'false'):
                for phase in ('predeadline', 'night', 'morning', 'dry-run'):
                    values = {'steps.authority.outputs.frozen': frozen,
                              'steps.research-isolation.outputs.active': isolated,
                              'steps.due.outputs.phase': phase}
                    code = re.sub(r'steps\.[\w.-]+', lambda m: repr(values[m[0]]), expression)
                    self.assertEqual(eval(code.replace('&&', ' and '), {'__builtins__': {}}),
                                     frozen == isolated == 'true' and phase == 'predeadline')
        encrypt = step('Encrypt changed state before persistence', WORKFLOW)
        full = step('Persist complete state before publication', WORKFLOW)
        self.assertNotIn('steps.critical-save', encrypt)
        self.assertNotIn('allow-compact:', full)
        self.assertIn("steps.encrypt-state.outputs.ready=='true'", full)
        self.assertLess(WORKFLOW.index('id: warm'), WORKFLOW.index('id: encrypt-state'))
        self.assertLess(WORKFLOW.index('id: encrypt-state'), WORKFLOW.index('id: publication-state-verified'))

    def test_frozen_isolated_lane_executes_no_optional_work_before_full_backup(self):
        lane = WORKFLOW[WORKFLOW.index('      - name: Checkout hash-locked research runtime\n'):]
        lane = lane.split('      - name: Encrypt changed state before persistence', 1)[0]
        values = {'steps.due.outputs.phase': 'predeadline', 'steps.authority.outputs.frozen': 'true',
                  'steps.authority.outputs.rescue_bootstrap': 'false',
                  'steps.research-isolation.outputs.active': 'true',
                  'steps.fast-lane.outputs.enabled': 'true', 'steps.critical-save.outputs.ready': 'true',
                  'steps.runtime.outcome': 'skipped', 'steps.deme-source.outcome': 'skipped'}
        count = 0
        for block in lane.split('      - name: ')[1:]:
            lines = block.splitlines()
            for index, line in enumerate(lines):
                if not line.startswith('        if: '):
                    continue
                expression = line.split('if: ', 1)[1]
                if expression == '>-':
                    # Folded conditions end at the next eight-space YAML key.
                    expression = ''
                    for part in lines[index + 1:]:
                        if part.startswith('          '):
                            expression += ' ' + part.strip()
                        else:
                            break
                expression = re.sub(r'(?:steps|env)\.[\w.-]+',
                                    lambda m: repr(values.get(m[0], '')), expression)
                expression = re.sub(r"hashFiles\([^)]*\)", "'present'", expression)
                expression = re.sub(r"contains\([^)]*\)", 'False', expression)
                expression = re.sub(r'!(?!=)', ' not ', expression)
                result = eval(expression.replace('&&', ' and ').replace('||', ' or '),
                              {'__builtins__': {}}, {})
                self.assertFalse(result, lines[0])
                count += 1
                break
        # The optional sealed-model reader adds one NIGHT-only step.
        self.assertEqual(count, 18)


    def test_m1_readback_is_optional_and_only_follows_successful_frozen_night(self):
        block = step('Read sealed M1 NIGHT', WORKFLOW)
        self.assertIn('continue-on-error: true', block)
        self.assertIn('verify_m1_night_readback_v1.py', block)
        expression = next(line.split('if: ', 1)[1] for line in block.splitlines()
                          if line.startswith('        if: '))
        for phase in ('predeadline', 'night', 'morning', 'dry-run'):
            for outcome in ('success', 'failure', 'skipped'):
                for frozen in ('true', 'false'):
                    for transport_only in ('true', 'false'):
                        values = {'steps.due.outputs.phase': phase,
                                  'steps.runtime.outcome': outcome,
                                  'steps.authority.outputs.frozen': frozen,
                                  'steps.authority.outputs.missing_morning_parent': '',
                                  'env.G11_NIGHT_TRANSPORT_ONLY': transport_only}
                        code = re.sub(r'(?:steps|env)\.[\w.-]+',
                                      lambda m: repr(values[m[0]]), expression)
                        actual = eval(code.replace('&&', ' and '), {'__builtins__': {}})
                        expected = (phase == 'night' and outcome == 'success'
                                    and frozen == 'true' and transport_only != 'true')
                        self.assertEqual(actual, expected)
                        values['steps.authority.outputs.missing_morning_parent'] = 'true'
                        typed = re.sub(r'(?:steps|env)\.[\w.-]+',
                                       lambda m: repr(values[m[0]]), expression)
                        self.assertFalse(eval(typed.replace('&&', ' and '), {'__builtins__': {}}))

    def test_recovery_precedes_capture_and_physical_full_base_identity_is_retained(self):
        names = ('Restore the exact newer compact checkpoint', 'Authenticate the compact recovery manifest',
                 'Restore only encrypted runtime state', 'Require the selected checkpoint to be restored exactly',
                 'Decrypt and validate restored state', 'Replay the newest authenticated compact checkpoint',
                 'Capture and lock dependency-free PREDEADLINE critical lane')
        positions = [WORKFLOW.index('- name: ' + name + '\n') for name in names]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('fail-on-cache-miss: true', step(names[0], WORKFLOW))
        restore = step(names[2], WORKFLOW)
        self.assertIn('steps.compact-recovery.outputs.base_key || steps.checkpoint-choice.outputs.cache_key', restore)
        self.assertIn('--base-key \'${{steps.restore-state.outputs.cache-matched-key}}\'',
                      step(names[5], WORKFLOW))
        self.assertIn('G11_PRIVATE_REPO_TOKEN: ${{secrets.G11_PRIVATE_REPO_TOKEN}}',
                      step(names[5], WORKFLOW))
        chain = step('Keep the predeadline relay alive between delayed cron starts', WORKFLOW)
        self.assertNotIn('steps.critical-save', chain)
        self.assertNotIn('steps.runtime.outcome', chain)
        self.assertIn("steps.critical.outcome=='success'", chain)
        self.assertIn("steps.critical-encrypt.outputs.ready=='true'", chain)


if __name__ == '__main__':
    unittest.main()
