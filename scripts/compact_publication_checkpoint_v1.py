"""Verify a complete saved base and authenticated delta before early delivery.

Only transport state is read here. Every file and directory remains covered by
the existing complete inventories; ordinary full backups still follow delivery.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tarfile
import tempfile
from urllib.parse import urlencode

import encrypt_runtime_state_v1 as checkpoint
from extract_runtime_state_v1 import extract_complete_state

BASE_SCHEMA = 'G11_AUTHENTICATED_PUBLICATION_BASE_V1'
PROOF_SCHEMA = 'G11_COMPLETE_COMPACT_PUBLICATION_PROOF_V1'
JST = timezone(timedelta(hours=9))
OUT = Path('.relay-output')


def require(ok, reason):
    if not ok:
        raise ValueError('G11_COMPACT_PUBLICATION_' + reason)


def digest(value):
    return hashlib.sha256(checkpoint.canonical(value)).hexdigest()


def secret():
    require(bool(os.environ.get('G11_PRIVATE_REPO_TOKEN')), 'SECRET_INPUT')
    value = (os.environ['G11_PRIVATE_REPO_TOKEN'] + '\n').encode()
    require(0 < len(value) <= 4096 and value.count(b'\n') == 1, 'SECRET_INPUT')
    return value


def decrypt(cipher, archive):
    with checkpoint.secret_pipe(secret()) as fd:
        result = subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
            '--passphrase-fd', str(fd), '--decrypt', '--output', str(archive), str(cipher)],
            pass_fds=(fd,), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=False)
    require(result.returncode == 0, 'AUTHENTICATION')


def authority(root, day):
    value = json.loads((root / 'daily-runtime' / day / 'authority.json').read_bytes())
    require(value.get('immutable') is True and value.get('operational_date_jst') == day,
            'AUTHORITY')
    return value


def retain_base(root, cipher, base_key, day):
    """Called only by the authenticated, complete extraction path below."""
    require(checkpoint.checkpoint_day(base_key) == day, 'BASE_DAY')
    saved = json.loads((OUT / 'base-inventory.json').read_bytes())
    require(saved.get('schema') == checkpoint.DELTA_SCHEMA, 'BASE_INDEX')
    inventory = checkpoint.validate_inventory(saved['inventory'])
    state = json.loads((root / 'relay-state.json').read_bytes())
    require(state.get('OPERATIONAL_DATE_JST') == day and state.get('MORNING_COMPLETE') is True,
            'BASE_STATE')
    owner = authority(root, day)
    name = 'daily-runtime/' + day + '/authority.json'
    require(inventory['files'][name]['sha256'] == checkpoint.file_sha(root / name),
            'BASE_AUTHORITY')
    checkpoint.atomic_json(OUT / 'authenticated-base.json', {
        'schema': BASE_SCHEMA, 'day': day, 'base_key': base_key,
        'cipher_sha256': checkpoint.file_sha(cipher), 'inventory_sha256': digest(inventory),
        'authority_sha256': owner['authority_sha256'],
        'runtime_source_sha': owner['runtime_source_sha']})


def restore(day, base_key):
    """Keep the prior full restore and cross-day reset, then bind its evidence."""
    root, cipher = Path('.relay-state'), Path('.relay-cache/state.tgz.gpg')
    (OUT / 'authenticated-base.json').unlink(missing_ok=True)
    root.mkdir(exist_ok=True)
    if not cipher.is_file():
        from missing_morning_rescue_v1 import initial_enabled
        require(not initial_enabled(day), 'MISSING_MORNING_FULL_CHECKPOINT_REQUIRED')
        return
    archive = Path(os.environ['RUNNER_TEMP']) / 'g11-relay-state.tgz'
    decrypt(cipher, archive)
    extract_complete_state(archive, root, inventory_path=OUT / 'base-inventory.json')
    metadata_path = root / 'relay-state.json'
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        if metadata.get('OPERATIONAL_DATE_JST') != day:
            # The separately admitted late rescue preserves the authenticated
            # previous NIGHT BEFORE the existing reset removes its inputs.
            # This creates no current-day canonical authority or prediction.
            from missing_morning_rescue_v1 import initial_enabled, preserve_previous_night
            if initial_enabled(day):
                preserve_previous_night(root, day, base_key,
                    os.environ['G11_MISSING_MORNING_APPROVED_SOURCE_SHA'])
            store = root / 'store'
            for name in ('manifest.json', 'scope.json', 'responses', 'rejected-responses',
                         'snapshots', 'ledger'):
                target = store / name
                if target.is_dir():
                    shutil.rmtree(target)
                elif target.exists():
                    target.unlink()
            rescue = root / 'rescue'
            if rescue.is_dir():
                shutil.rmtree(rescue)
            elif rescue.exists():
                rescue.unlink()
            metadata = {'SCHEMA': 'G11_PRIVATE_PUBLIC_RELAY_STATE_V1',
                'OPERATIONAL_DATE_JST': day, 'MORNING_COMPLETE': False, 'LAST_PHASE': None,
                'LAST_STORE_SHA256': None, 'LAST_PUBLISHED_FEED_SHA256': None}
            metadata_path.write_text(json.dumps(metadata, sort_keys=True, separators=(',', ':'))
                                     + '\n', encoding='utf-8')
    from missing_morning_rescue_v1 import has_retained_parent, verify_parent, verify_boundary
    if has_retained_parent(root, day):
        boundary = root / 'rescue/boundary.json'
        if boundary.exists():
            verify_boundary(root / 'rescue', day, allow_night_rollover=True)
            if (root / 'rescue/feed.json').is_file():
                from rescue_compact_checkpoint_v1 import retain_base as retain_typed_base
                retain_typed_base(day, base_key)
        else:
            verify_parent(root, day)
        # Only the verified typed lane releases its completed decrypt scratch.
        # Retention/replay use the extracted full inventory and original
        # ciphertext; no later step reads this plaintext archive.
        archive.unlink()
    try:
        retain_base(root, cipher, base_key, day)
    except (OSError, ValueError, KeyError, TypeError):
        # A legacy/cross-day base still follows the original full-checkpoint path.
        (OUT / 'authenticated-base.json').unlink(missing_ok=True)
        print('G11_COMPACT_PUBLICATION_BASE=UNAVAILABLE_FULL_CHECKPOINT_RETAINED', flush=True)


def verify_manifest(manifest, archive, *, root, cipher, ready, base, result):
    """Prove complete reconstruction without rewriting any live state file."""
    day, run = ready['day'], ready['run_id']
    require(checkpoint.compact_manifest_stage(ready) == checkpoint.compact_manifest_stage(manifest),
            'MANIFEST_STAGE')
    require(base.get('schema') == BASE_SCHEMA and base.get('day') == day
            and base.get('base_key') == ready['base_key'] == manifest['base_key']
            and base.get('cipher_sha256') == manifest['base_cipher_sha256']
            == checkpoint.file_sha(cipher), 'BASE_BINDING')
    saved = json.loads((OUT / 'base-inventory.json').read_bytes())
    require(saved.get('schema') == checkpoint.DELTA_SCHEMA
            and saved.get('inventory') == manifest['base']
            and base['inventory_sha256'] == digest(manifest['base']), 'BASE_INVENTORY')
    require(int(ready['base_key'].split(day + '-')[1].split('-')[0]) < int(run), 'BASE_RUN')
    # inspect_delta verifies the exact replacement list and full path/mode/size
    # inventories. Authenticate and hash every replacement from the remote readback.
    with tarfile.open(archive, 'r:gz') as source:
        for name in manifest['changed']:
            item = manifest['target']['files'][name]
            payload = hashlib.sha256()
            with source.extractfile('changes/' + name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    payload.update(block)
            require(payload.hexdigest() == item['sha256'], 'REPLACEMENT_BYTES')
    require(checkpoint.snapshot_state(root) == manifest['target'], 'TARGET_INVENTORY')
    owner = authority(root, day)
    name = 'daily-runtime/' + day + '/authority.json'
    require(manifest['base']['files'][name] == manifest['target']['files'][name]
            and owner['authority_sha256'] == base['authority_sha256']
            and owner['runtime_source_sha'] == base['runtime_source_sha'], 'AUTHORITY_CHANGED')
    state = json.loads((root / 'relay-state.json').read_bytes())
    gate = state.get('CRITICAL', {})
    require(result.get('OPERATIONAL_DATE_JST') == day and result.get('CRITICAL') == gate
            and state.get('OPERATIONAL_DATE_JST') == day and state.get('MORNING_COMPLETE') is True
            and gate.get('SCHEMA') == 'G11_PREDEADLINE_CRITICAL_CHECKPOINT_V1'
            and gate.get('CRITICAL_CHECKPOINT_STATUS') == 'PASS'
            and gate.get('OPERATIONAL_DATE') == day and gate.get('LAST_CRITICAL_RUN_ID') == run
            and gate.get('POST_DEADLINE_GENERATION') == 0
            and gate.get('LAST_TIMELY_SOURCE_COUNT', 0) > 0
            and gate.get('AUTHORITY_SHA256') == owner['authority_sha256']
            and gate.get('RUNTIME_SOURCE_SHA') == owner['runtime_source_sha'], 'TARGET_BINDING')
    proof = {'schema': PROOF_SCHEMA, 'day': day, 'run_id': run,
        'checkpoint_key': ready['checkpoint_key'], 'base_key': ready['base_key'],
        'base_cipher_sha256': base['cipher_sha256'], 'delta_key': ready['delta_key'],
        'delta_cipher_sha256': ready['cipher_sha256'],
        'target_inventory_sha256': digest(manifest['target']),
        'authority_sha256': owner['authority_sha256'], 'runtime_source_sha': owner['runtime_source_sha']}
    if checkpoint.compact_manifest_stage(manifest) == 'warm':
        require(ready['publication_key'] == manifest['publication_key']
                and ready['publication_attempt'] == manifest['publication_attempt'], 'PUBLICATION_STAGE_KEY')
        checkpoint.validate_prior_target(manifest)
        protected = checkpoint.protected_inventory(root, manifest['prior_target'], owner, day)
        require(protected == manifest['prior_protected'], 'PRIOR_PROTECTED_SET')
        proof.update(capture_stage='warm', publication_attempt=ready['publication_attempt'],
            publication_key=ready['publication_key'], prior_delta_key=manifest['prior_delta_key'],
            prior_delta_cipher_sha256=manifest['prior_delta_cipher_sha256'],
            prior_target_inventory_sha256=digest(manifest['prior_target']))
    return proof


def require_remote_base(base_key, *, query=None):
    """Reject a known missing dependency without downloading its large bytes."""
    repository = os.environ['GITHUB_REPOSITORY']
    require(repository == 'tatsuuut/-g11-official-data-relay', 'BASE_REPOSITORY')
    url = 'repos/' + repository + '/actions/caches?' + urlencode({
        'key': base_key, 'ref': 'refs/heads/main', 'per_page': 100})
    if query is None:
        response = subprocess.run(['gh', 'api', url], capture_output=True,
            text=True, timeout=12, check=True)
        value = json.loads(response.stdout)
    else:
        value = query(url)
    require(type(value) is dict and type(value.get('actions_caches')) is list
            and any(type(row) is dict and row.get('key') == base_key
                    and row.get('ref') == 'refs/heads/main'
                    for row in value['actions_caches']), 'REMOTE_BASE_MISSING')


def verify(key, readback_hit, *, capture_stage='critical'):
    proof_path = OUT / ('warm-publication-proof.json' if capture_stage == 'warm' else 'compact-publication-proof.json')
    proof_path.unlink(missing_ok=True)
    require(readback_hit == 'true', 'EXACT_READBACK')
    ready = checkpoint.compact_ready(key, capture_stage=capture_stage)
    require(ready is not None and ready['day'] >= '2026-11-27'
            and ready['day'] == datetime.now(JST).date().isoformat(),
            'CURRENT_READY')
    require(checkpoint.compact_manifest_stage(ready) == capture_stage, 'CAPTURE_STAGE')
    base = json.loads((OUT / 'authenticated-base.json').read_bytes())
    with tempfile.TemporaryDirectory(prefix='g11-compact-publication-') as folder:
        archive = Path(folder) / 'readback.tgz'
        decrypt(checkpoint.compact_paths(capture_stage)[0], archive)
        manifest = checkpoint.inspect_delta(archive, day=ready['day'], checkpoint_key=ready['checkpoint_key'])
        if capture_stage == 'warm':
            first, first_sha = checkpoint.authenticated_first_manifest(secret(), day=ready['day'], run_id=ready['run_id'])
            require(manifest['prior_target'] == first['target']
                    and manifest['prior_delta_key'] == first['delta_key']
                    and manifest['prior_delta_cipher_sha256'] == first_sha,
                    'FIRST_TARGET_BINDING')
        proof = verify_manifest(manifest, archive, root=Path('.relay-state'),
            cipher=Path('.relay-cache/state.tgz.gpg'), ready=ready, base=base,
            result=json.loads((OUT / 'result.json').read_bytes()))
    require_remote_base(ready['base_key'])
    checkpoint.atomic_json(proof_path, proof)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('ready=true\n')
    print('G11_COMPLETE_COMPACT_PUBLICATION_READBACK=PASS', flush=True)


def local_tree_identity(root):
    """Bind all archive members on this Linux runner without rereading cold file bytes."""
    fingerprint = hashlib.sha256()

    def visit(path, relative, info):
        directory = stat.S_ISDIR(info.st_mode)
        if not directory and not stat.S_ISREG(info.st_mode):
            raise ValueError('UNSUPPORTED_CHECKPOINT_MEMBER')
        metadata = (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid,
                    info.st_gid, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        fingerprint.update(os.fsencode(relative) + b'\0' + str(metadata).encode('ascii') + b'\0')
        if directory:
            with os.scandir(path) as entries:
                for entry in sorted(entries, key=lambda item: item.name):
                    visit(entry.path, relative + '/' + entry.name, entry.stat(follow_symlinks=False))

    visit(root, '.', root.lstat())
    return fingerprint.hexdigest()


def full_checkpoint(mode, day, reuse):
    """Reuse only this run's unchanged, physically read-back complete ciphertext."""
    root = Path('.relay-state')
    cipher = Path('.relay-cache/state.tgz.gpg')
    candidate = OUT / 'full-delivery-candidate.json'
    run = os.environ.get('GITHUB_RUN_ID', '')
    scope = [day, run, os.environ.get('GITHUB_RUN_ATTEMPT', '')]
    allowed = (reuse == 'true' and run.isdecimal() and scope[2] == '1'
               and day == datetime.now(JST).date().isoformat()
               and os.environ.get('GITHUB_REPOSITORY') == 'tatsuuut/-g11-official-data-relay'
               and os.environ.get('GITHUB_REF') == 'refs/heads/main')
    tree = None
    if allowed:
        try:
            if mode == 'full':
                candidate.unlink(missing_ok=True)
                tree = local_tree_identity(root)
            else:
                saved = json.loads(candidate.read_bytes())
                expected = saved['cipher']
                if (saved['scope'] == scope and len(expected) == 64
                        and (OUT / 'publication-state.sha256').read_text() == f'{expected}  {cipher}\n'
                        and stat.S_ISREG(cipher.lstat().st_mode)
                        and saved['tree'] == local_tree_identity(root)
                        and checkpoint.file_sha(cipher) == expected):
                    print('G11_DELIVERY_FULL_CHECKPOINT=REUSED_VERIFIED_BYTES', flush=True)
                    return
        except (OSError, ValueError, TypeError, KeyError):
            pass
    with checkpoint.secret_pipe(secret()) as fd:
        checkpoint.encrypt(root, cipher, passphrase_fd=fd)
    if tree is not None:
        try:
            checkpoint.atomic_json(candidate, {'scope': scope, 'tree': tree,
                                               'cipher': checkpoint.file_sha(cipher)})
        except (OSError, ValueError):
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('restore', 'verify', 'full', 'delivery'))
    parser.add_argument('--day')
    parser.add_argument('--reuse', default='false')
    parser.add_argument('--base-key', default='')
    parser.add_argument('--checkpoint-key')
    parser.add_argument('--readback-hit')
    parser.add_argument('--capture-stage', choices=('critical', 'warm'), default='critical')
    args = parser.parse_args()
    if args.mode in ('full', 'delivery'):
        full_checkpoint(args.mode, args.day, args.reuse)
    elif args.mode == 'restore':
        require(args.day is not None, 'RESTORE_DAY')
        restore(args.day, args.base_key)
    else:
        verify(args.checkpoint_key, args.readback_hit, capture_stage=args.capture_stage)


if __name__ == '__main__':
    main()
