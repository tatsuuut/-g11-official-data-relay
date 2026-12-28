"""Synthetic shared P3 checkpoints. No models, network, runtime or live secrets."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest

import p3_shared_state_v1 as shared
from extract_runtime_state_v1 import extract_complete_state


DAY = '2099-03-08'
OLD = '2099-03-07'
OLDER = '2099-03-06'
NEXT = '2099-03-09'
ROOT = Path('store/g11/p3-true-only-v2')
NAMES = tuple(f'{stage}_tactical_{pos}.py.bin'
              for stage in ('morning', 'pre_race') for pos in ('head', 'second', 'third'))
REJECTED = (ValueError, OSError, KeyError, TypeError)


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def seal(data, field):
    data = dict(data)
    data.pop(field, None)
    return {**data, field: digest(dump(data))}


def fixture(root, day, *, different=False):
    folder = root / ROOT / day
    folder.mkdir(parents=True)
    models = {}
    for i, name in enumerate(NAMES):
        raw = bytes([i + 1, 0, 255]) * (i + 13)
        if different and i == 2:
            raw = b'!' + raw[1:]
        path = folder / name
        path.write_bytes(raw)
        path.chmod((0o600, 0o640, 0o644)[i % 3])
        stamp = 1700000000 + int(day[-2:]) * 1000 + i
        os.utime(path, (stamp, stamp))
        role = name.split('.')[0].replace('tactical', 'true').upper()
        models[role] = {'NUMERIC_DATA': {'FILE': name, 'SHA256': digest(raw), 'BYTES': len(raw)}}
    manifest = {'SCHEMA': 'G11_P3_TRUE_ONLY_MODELS_V2', 'MODELS': models,
                'OPERATIONAL_DATE_JST': day}
    (folder / 'manifest.json').write_bytes(dump(seal(manifest, 'CONTENT_SHA256')))
    (folder / (NAMES[0] + '.keep')).write_bytes(b'not numeric')
    (folder / 'other.py').write_bytes(b'not a model')
    return folder


def bind(root):
    path = root / 'daily-runtime' / DAY
    receipts = path / 'bindings/MORNING'
    receipts.mkdir(parents=True)
    owner = seal({'immutable': True, 'schema': 'G11_DAILY_RUNTIME_AUTHORITY_V1',
                  'operational_date_jst': DAY, 'runtime_source_sha': 'a' * 40}, 'authority_sha256')
    (path / 'authority.json').write_bytes(dump(owner))
    locks = {p.relative_to(root / 'store').as_posix(): digest(p.read_bytes())
             for p in (root / ROOT / DAY).iterdir()}
    binding = seal({'schema': 'G11_DAILY_PHASE_AUTHORITY_BINDING_V1', 'executed': True,
                    'phase': 'MORNING', 'operational_date_jst': DAY, 'lock_files': locks,
                    'authority_sha256': owner['authority_sha256'],
                    'runtime_source_sha': owner['runtime_source_sha']}, 'binding_sha256')
    (receipts / (binding['binding_sha256'] + '.json')).write_bytes(dump(binding))
    (root / 'relay-state.json').write_bytes(dump({'OPERATIONAL_DATE_JST': DAY, 'MORNING_COMPLETE': True}))


def files(root):
    return {str(p.relative_to(root)): (digest(p.read_bytes()), stat.S_IMODE(p.stat().st_mode),
                                      int(p.stat().st_mtime))
            for p in root.rglob('*') if p.is_file()}


class SharedNumericTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base / 'saved'
        self.work = self.base / 'work'
        self.work.mkdir()
        self.today = fixture(self.root, DAY)
        self.old = fixture(self.root, OLD)
        bind(self.root)

    def plan(self):
        return shared.plan(self.root, DAY, self.work)

    def pack(self):
        prefix, tail, confirm = self.plan()
        archive = self.base / 'state.tgz'
        subprocess.run(['tar', '-I', 'gzip -1', '-cf', str(archive), *prefix,
                        '-C', str(self.root), '.', *tail],
                       check=True, capture_output=True)
        confirm()
        return archive

    def stage(self, name='stage'):
        dest = self.base / name
        shutil.copytree(self.root, dest)
        marker = dest / shared.INDEX
        shutil.copy2(self.work / shared.INDEX, marker)
        for day in json.loads(marker.read_bytes())['rows']:
            for item in NAMES:
                (dest / ROOT / day / item).unlink()
        return dest

    def test_gnu_tar_authenticated_reader_reconstructs_regular_independent_files(self):
        fixture(self.root, OLDER)
        fixture(self.root, NEXT)
        fixture(self.root, '2099-03-05', different=True)
        fixture(self.root, '2099-02-30')
        original = files(self.root)
        archive = self.pack()
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            self.assertTrue(all(m.isfile() or m.isdir() for m in members))
            names = {str(Path(m.name)) for m in members if m.isfile()}
            self.assertEqual(names - set(original), {shared.INDEX})
            self.assertEqual(set(original) - names,
                             {str(ROOT / d / n) for d in (OLD, OLDER) for n in NAMES})
        dest = self.base / 'restored'
        inventory = self.base / 'inventory.json'
        extract_complete_state(archive, dest, decompressor='python', inventory_path=inventory)
        self.assertEqual(files(dest), original)
        self.assertEqual(set(json.loads(inventory.read_bytes())['inventory']['files']), set(original))
        self.assertFalse((dest / shared.INDEX).exists())
        for name in NAMES:
            paths = [dest / ROOT / d / name for d in (DAY, OLD, OLDER)]
            self.assertTrue(all(p.is_file() and p.lstat().st_nlink == 1 for p in paths))
            self.assertEqual(len({p.stat().st_ino for p in paths}), 3)
        self.assertEqual(files(self.root), original)

    def test_plain_archive_reader_unchanged(self):
        archive = self.base / 'ordinary.tgz'
        subprocess.run(['tar', '-czf', str(archive), '-C', str(self.root), '.'], check=True)
        dest = self.base / 'plain'
        extract_complete_state(archive, dest, decompressor='python')
        self.assertEqual(files(dest), files(self.root))

    def test_an_incomplete_or_untrusted_old_set_stays_entirely_in_the_archive(self):
        bad = [fixture(self.root, '2099-02-%02d' % d) for d in range(1, 6)]
        (bad[0] / NAMES[0]).unlink()
        (bad[1] / NAMES[1]).chmod(0o755)
        (bad[2] / NAMES[2]).write_bytes(b'damaged')
        (bad[3] / 'manifest.json').write_bytes(b'{}')
        (bad[4] / NAMES[3]).write_bytes(b'')
        prefix, _, _ = self.plan()
        self.assertEqual({arg for arg in prefix if arg.startswith('--exclude=')},
                         {'--exclude=./'+(ROOT / OLD / n).as_posix() for n in NAMES})

    def test_no_complete_prior_set_or_reserved_marker(self):
        (self.root / shared.INDEX).write_bytes(b'keep me')
        with self.assertRaises(REJECTED):
            self.plan()
        self.assertEqual((self.root / shared.INDEX).read_bytes(), b'keep me')
        (self.root / shared.INDEX).unlink()
        (self.old / NAMES[-1]).unlink()
        with self.assertRaises(REJECTED):
            self.plan()
        self.assertFalse((self.work / shared.INDEX).exists())

    def test_invalid_day_relay_and_untrusted_morning_are_not_authorized(self):
        for day in (NEXT, '2099-02-30', '20990308', '../' + DAY):
            with self.subTest(day=day), self.assertRaises(REJECTED):
                shared.plan(self.root, day, self.work)
        relay = self.root / 'relay-state.json'
        original = relay.read_bytes()
        relay.write_bytes(dump({'OPERATIONAL_DATE_JST': DAY, 'MORNING_COMPLETE': False}))
        with self.assertRaises(REJECTED):
            self.plan()
        relay.write_bytes(original)
        folder = self.root / 'daily-runtime' / DAY / 'bindings/MORNING'
        original = next(folder.iterdir())
        binding = json.loads(original.read_bytes())
        binding['lock_files'][(ROOT / DAY / NAMES[0]).relative_to('store').as_posix()] = '0' * 64
        changed = seal(binding, 'binding_sha256')
        original.unlink()
        (folder / (changed['binding_sha256'] + '.json')).write_bytes(dump(changed))
        with self.assertRaises(REJECTED):
            self.plan()

    def test_unreadable_layout_and_non_regular_inputs_cannot_be_references(self):
        for folder in (self.today, self.old):
            target = folder / NAMES[0]
            for kind in ('link', 'hardlink', 'directory', 'missing', 'different'):
                with self.subTest(day=folder.name, kind=kind):
                    backup = self.base / 'backup'
                    target.rename(backup)
                    if kind == 'link':
                        target.symlink_to(backup)
                    elif kind == 'hardlink':
                        os.link(backup, target)
                    elif kind == 'directory':
                        target.mkdir()
                    elif kind == 'different':
                        target.write_bytes(b'X' + backup.read_bytes()[1:])
                    with self.assertRaises(REJECTED):
                        self.plan()
                    if kind == 'directory':
                        target.rmdir()
                    else:
                        target.unlink(missing_ok=True)
                    backup.rename(target)

    def test_archive_cannot_commit_when_proof_inputs_change(self):
        base = self.root / 'daily-runtime' / DAY
        marker = self.work / shared.INDEX
        for path in (self.old / 'manifest.json', self.today / 'manifest.json',
                     self.root / 'relay-state.json', base / 'authority.json',
                     next((base / 'bindings/MORNING').iterdir()), marker):
            with self.subTest(path=path.name):
                _, _, confirm = self.plan()
                raw = path.read_bytes()
                path.write_bytes(b'{}')
                with self.assertRaises(REJECTED):
                    confirm()
                path.write_bytes(raw)
                marker.unlink()

    def test_post_archive_confirmation_detects_changed_members(self):
        _, _, confirm = self.plan()
        path = self.old / NAMES[0]
        replacement = self.base / 'replace'
        shutil.copy2(path, replacement)
        os.replace(replacement, path)
        with self.assertRaises(REJECTED):
            confirm()

    def test_confirm_rejects_changed_current_mode(self):
        _, _, confirm = self.plan()
        (self.today / NAMES[0]).chmod(0o640)
        with self.assertRaises(REJECTED):
            confirm()

    def test_work_marker_cannot_be_overwritten(self):
        marker = self.work / shared.INDEX
        marker.write_bytes(b'use another directory')
        with self.assertRaises(REJECTED):
            self.plan()
        self.assertEqual(marker.read_bytes(), b'use another directory')

    def test_permissions_are_checked_for_both_copies(self):
        for folder in (self.today, self.old):
            path = folder / NAMES[2]
            for mode in (0o400, 0o660, 0o700, 0o777):
                with self.subTest(day=folder.name, mode=mode):
                    path.chmod(mode)
                    with self.assertRaises(REJECTED):
                        self.plan()
            path.chmod(0o644)
        self.plan()

    def test_unsupported_old_timestamp_does_not_remove_other_data(self):
        old = self.old / NAMES[0]
        os.utime(old, (-1, -1))
        with self.assertRaises(REJECTED):
            self.plan()
        fixture(self.root, OLDER)
        prefix, _, _ = self.plan()
        self.assertEqual({a.split('=')[1] for a in prefix if a.startswith('--exclude=')},
                         {'./'+(ROOT / OLDER / n).as_posix() for n in NAMES})

    def test_ambiguous_morning_binding_and_wrong_day_metadata_are_rejected(self):
        folder = self.root / 'daily-runtime' / DAY / 'bindings/MORNING'
        duplicate = folder / 'second.json'
        shutil.copy2(next(folder.iterdir()), duplicate)
        with self.assertRaises(REJECTED):
            self.plan()
        duplicate.unlink()
        path = self.old / 'manifest.json'
        manifest = json.loads(path.read_bytes())
        manifest['OPERATIONAL_DATE_JST'] = DAY
        path.write_bytes(dump(seal(manifest, 'CONTENT_SHA256')))
        with self.assertRaises(REJECTED):
            self.plan()

    def test_marker_validation_and_reference_scope(self):
        self.plan()
        for kind in ('unknown', 'bad_digest', 'missing', 'unsigned', 'duplicate', 'bad_mode',
                     'bad_schema', 'bad_signature', 'max_days', 'today', 'future', 'path', 'invalid_day', 'empty',
                     'extra_member', 'mode', 'time', 'type', 'authority', 'manifest', 'numeric'):
            with self.subTest(kind=kind):
                dest = self.stage(kind)
                marker = dest / shared.INDEX
                index = json.loads(marker.read_bytes())
                row = index['rows'][OLD]
                if kind == 'unknown':
                    index['other'] = 1
                if kind == 'bad_digest':
                    index['numeric_sha256'] = 'b' * 64
                if kind == 'missing':
                    del row[NAMES[-1]]
                if kind == 'bad_schema':
                    index['schema'] = 'wrong'
                if kind in ('today', 'future', 'path', 'invalid_day'):
                    key = {'today': DAY, 'future': NEXT, 'path': '../bad', 'invalid_day': '2099-02-30'}[kind]
                    index['rows'] = {key: row}
                if kind == 'max_days':
                    index['rows'] = {'%04d-12-31' % (year + 2000): row for year in range(65)}
                if kind == 'empty':
                    index['rows'] = {}
                if kind == 'extra_member':
                    row['../rogue'] = [0o600, 1]
                if kind == 'mode':
                    row[NAMES[0]][0] = 0o777
                if kind == 'time':
                    row[NAMES[0]][1] = 2**34
                if kind == 'type':
                    row[NAMES[0]][1] = True
                index = seal(index, 'sha256')
                if kind == 'bad_signature':
                    index['sha256'] = 'b' * 64
                if kind == 'unsigned':
                    index.pop('sha256')
                raw = dump(index)
                marker.write_bytes(raw if kind != 'duplicate' else b'{"day":"duplicate",'+raw[1:])
                if kind == 'bad_mode':
                    marker.chmod(0o644)
                if kind == 'authority':
                    (dest / 'daily-runtime' / DAY / 'authority.json').unlink()
                if kind == 'manifest':
                    (dest / ROOT / OLD / 'manifest.json').write_bytes(b'{}')
                if kind == 'numeric':
                    (dest / ROOT / DAY / NAMES[-1]).write_bytes(b'bad')
                with self.assertRaises(REJECTED):
                    shared.rehydrate(dest)
                self.assertTrue(marker.exists())
                self.assertFalse(any((dest / ROOT / OLD / n).exists() for n in NAMES))

    def test_one_collision_refuses_every_row_before_writing(self):
        fixture(self.root, OLDER)
        self.plan()
        dest = self.stage()
        conflict = dest / ROOT / OLD / NAMES[-1]
        conflict.write_bytes(b'untouched')
        with self.assertRaises(REJECTED):
            shared.rehydrate(dest)
        self.assertEqual(conflict.read_bytes(), b'untouched')
        self.assertTrue(all(not (dest / ROOT / OLDER / n).exists() for n in NAMES))

    def test_bad_archive_cannot_expose_partial_destination(self):
        self.plan()
        source = self.stage()
        (source / ROOT / DAY / NAMES[0]).unlink()
        archive = self.base / 'broken.tgz'
        subprocess.run(['tar', '-czf', str(archive), '-C', str(source), '.'], check=True)
        dest = self.base / 'none'
        inventory = self.base / 'inventory'
        with self.assertRaises(REJECTED):
            extract_complete_state(archive, dest, decompressor='python', inventory_path=inventory)
        self.assertFalse(dest.exists())
        self.assertFalse(inventory.exists())



class SharedWriterScopeTests(unittest.TestCase):
    def test_predeadline_only(self):
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/g11-free-runner.yml').read_text()
        key='G11_SHARE_P3_DAY: '
        self.assertEqual(2,workflow.count(key))
        condition=("steps.due.outputs.phase=='predeadline'&&"
                   "steps.authority.outputs.frozen=='true'&&steps.critical-publish.outcome=='success'"
                   "&&steps.due.outputs.operational_date||''")
        for name in ('encrypt-state','delivery-state'):
            step=workflow.split('        id: '+name+'\n',1)[1].split('      - name:',1)[0]
            self.assertIn(key+'$'+'{{'+condition+'}}',step)
        self.assertIn('mv .relay-cache/state-delivery.tgz.gpg .relay-cache/state.tgz.gpg',workflow)

    def test_production_writer_and_plain_fallback_with_ephemeral_key(self):
        if os.environ.get('G11_REQUIRE_ENCRYPTION_TESTS')!='1':
            self.skipTest('requires local GPG agent sockets in runner CI')
        import secrets
        import encrypt_runtime_state_v1 as codec
        with tempfile.TemporaryDirectory() as work:
            base=Path(work)
            src=base/'state'
            fixture(src,DAY)
            fixture(src,OLD)
            bind(src)
            before=codec.snapshot_state(src)
            for label,day,expect in [('plain','',False),('shared',DAY,True),('untrusted',NEXT,False)]:
                secret=secrets.token_hex(32).encode()+b'\n'
                cipher=base/(label+'.gpg')
                tgz=base/(label+'.tgz')
                with codec.secret_pipe(secret) as fd:
                    codec.encrypt(src,cipher,passphrase_fd=fd,shared_day=day)
                with codec.secret_pipe(secret) as fd:
                    subprocess.run(['gpg','--batch','--yes','--pinentry-mode','loopback',
                        '--passphrase-fd',str(fd),'--decrypt','--output',str(tgz),str(cipher)],
                        pass_fds=(fd,),capture_output=True,check=True)
                with tarfile.open(tgz,'r:gz') as archive:
                    self.assertEqual(shared.INDEX in archive.getnames(),expect)
                dest=base/label
                extract_complete_state(tgz,dest)
                self.assertEqual(before,codec.snapshot_state(dest))
                self.assertEqual(before,codec.snapshot_state(src))

if __name__ == '__main__':
    unittest.main()
