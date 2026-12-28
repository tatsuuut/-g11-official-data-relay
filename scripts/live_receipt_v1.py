"""Bind one extra LIVE delivery receipt to an already verified, complete checkpoint.

Never overlay the physical base before an authenticated cumulative replay.
The usual full receipt save remains the fallback for any other change.
"""
from __future__ import annotations
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

import compact_publication_checkpoint_v1 as publication
import encrypt_runtime_state_v1 as ck

ROOT = Path('.relay-state')
OUT = Path('.relay-output')
CIPHER = Path('.relay-cache/state.tgz.gpg')
SIDE = OUT / 'site-receipt.gpg'
BEFORE = OUT / 'receipt-before.json'
INSPECTED = OUT / 'receipt-inspected.json'
MODES = OUT / 'receipt-source-modes.json'
EXPECTED = OUT / 'receipt-expected.json'
ROW = OUT / 'restored-receipt.json'
PREFIX = 'g11-site-receipt-v1-'
FULL = r'g11-state-v4-published-(20\d\d-\d\d-\d\d)-([1-9][0-9]*)-1-checkpoint'
SCHEMA = 'G11_SINGLE_LIVE_RECEIPT_V1'
REPO = 'tatsuuut/-g11-official-data-relay'
COMMIT_STEP = 'Commit the verified additional LIVE receipt'


def require(ok, name):
    if not ok:
        raise ValueError('G11_LIVE_RECEIPT_' + name)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(ck.canonical(value))


def read(path, limit=8192):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit, 'FILE')
    return path.read_bytes()


def key(day):
    run = os.environ['GITHUB_RUN_ID']
    datetime.strptime(day, '%Y-%m-%d')
    require(os.environ['GITHUB_REPOSITORY'] == REPO and os.environ['GITHUB_REF'] == 'refs/heads/main'
            and os.environ['GITHUB_RUN_ATTEMPT'] == '1' and re.fullmatch('[1-9][0-9]*', run), 'SCOPE')
    return f'g11-state-v4-published-{day}-{run}-1-checkpoint'


def record_modes(day):
    """Keep original permissions. A data-filtered tar restore rebuilds directories."""
    full = key(day)
    modes = {}
    pending = [(ROOT, '')]
    while pending:
        directory, prefix = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                name = prefix + entry.name
                info = entry.stat(follow_symlinks=False)
                mode = stat.S_IMODE(info.st_mode)
                if stat.S_ISDIR(info.st_mode):
                    modes[name] = mode
                    pending.append((entry.path, name + '/'))
                else:
                    # Accept only modes preserved by the ordinary data filter.
                    require(stat.S_ISREG(info.st_mode) and mode <= 0o777 and mode & 0o600 == 0o600
                            and not mode & 0o022 and (mode & 0o100 or not mode & 0o011), 'FILE_MODE')
    ck.atomic_json(MODES, {'full': full, 'directories': modes})


def prepare(day, root=ROOT):
    """Keep an independent full inventory, never replace the previous delta base."""
    full = key(day)
    if root == ROOT:
        record_modes(day)
    ck.atomic_json(BEFORE, {'full': full, 'inventory': ck.validate_inventory(ck.snapshot_state(root))})


def inspect_full(day, *, fd=None):
    """Use the actual encrypted checkpoint and the ordinary extractor, including P3.

    Mode changes during extraction must disqualify omission too. Do not infer
    the inventory from the live tree, or alter the previous recovery base.
    """
    full = key(day)
    require(MODES.is_file(), 'MODES')
    scratch = os.environ['RUNNER_TEMP']
    require(shutil.disk_usage(scratch).free >= 2 * CIPHER.stat().st_size + 12 * 1024**3, 'SPACE')
    cipher = ck.file_sha(CIPHER)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        archive, root = Path(folder) / 'check.gz', Path(folder) / 'state'
        if fd is None:
            publication.decrypt(CIPHER, archive)
        else:
            # The background check receives one passphrase descriptor. Only
            # GPG reads it, and no repository or Actions token is inherited.
            with os.fdopen(fd, 'rb') as pipe:
                subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
                                '--passphrase-fd', str(pipe.fileno()), '--decrypt', '--output',
                                str(archive), str(CIPHER)], pass_fds=(pipe.fileno(),),
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        publication.extract_complete_state(archive, root)
        prepare(day, root)
    ck.atomic_json(INSPECTED, {'full': full, 'cipher': cipher, 'inventory': ck.file_sha(BEFORE)})


def require_inspected(day):
    proof = json.loads(read(INSPECTED))
    require(proof['full'] == key(day) and proof['inventory'] == ck.file_sha(BEFORE)
            and read(OUT / 'publication-state.sha256') ==
            (proof['cipher'] + '  ' + str(CIPHER) + '\n').encode(), 'INSPECTION')


def evidence(day, ack, body_sha):
    require(re.fullmatch('[a-f0-9]{64}', ack) and re.fullmatch('[a-f0-9]{64}', body_sha), 'ACK')
    folder = 'daily-runtime/' + day
    owner = json.loads(read(ROOT / folder / 'authority.json', 512000))
    signature = owner.pop('authority_sha256')
    require(owner['schema'] == 'G11_DAILY_RUNTIME_AUTHORITY_V1' and owner['immutable'] is True
            and owner['operational_date_jst'] == day and digest(owner) == signature
            and re.fullmatch('[a-f0-9]{40}', owner['runtime_source_sha']), 'AUTHORITY')
    receipt = dict(schema='G11_DAILY_SITE_DELIVERY_RECEIPT_V1', phase='PREDEADLINE',
                   operational_date_jst=day, authority_sha256=signature,
                   runtime_source_sha=owner['runtime_source_sha'], site_payload_sha256=ack,
                   site_get_sha256=body_sha, http_success=True, site_get_readback='PASS')
    raw = ck.canonical(dict(receipt, receipt_sha256=digest(receipt))) + b'\n'
    name = folder + '/delivery/PREDEADLINE/' + ack + '.json'
    return name, raw, {'sha256': sha(raw), 'mode': 0o600, 'size': len(raw)}


def target(before, name, row):
    require(name not in before['files'] and name not in before['directories']
            and name.rpartition('/')[0] in before['directories'], 'NOT_NEW')
    return {'files': {**before['files'], name: row}, 'directories': before['directories']}


def seal(day):
    full = key(day)
    saved = json.loads(read(BEFORE, ck.INDEX_LIMIT))
    require(saved['full'] == full, 'RUN')
    cipher_sha = ck.file_sha(CIPHER)
    require(read(OUT / 'publication-state.sha256') == (cipher_sha + '  ' + str(CIPHER) + '\n').encode(), 'FULL')
    ack = read(OUT / 'hot-delta-accepted', 65).decode('ascii')
    require(len(ack) == 65 and ack.endswith('\n'), 'ACK_FILE')
    body = OUT / 'hot-delta-readback.json'
    require(body.is_file() and not body.is_symlink() and body.stat().st_size > 0, 'GET')
    name, raw, row = evidence(day, ack[:-1], ck.file_sha(body))
    require(read(ROOT / name) == raw, 'RECEIPT_BYTES')
    before = ck.validate_inventory(saved['inventory'])
    modes = json.loads(read(MODES, ck.INDEX_LIMIT))
    require(modes['full'] == full and modes['directories'].keys() == before['directories'].keys(), 'MODES')
    # Require exact original modes at delivery; bind the separate reader proof
    # to the ordinary extracted directory modes, with all files unchanged.
    source = dict(before, directories=modes['directories'])
    m = ck.delta_manifest(ROOT, source, full, cipher_sha)
    require(m['day'] == day and m['run_id'] == os.environ['GITHUB_RUN_ID']
            and m['changed'] == [name] and m['target'] == target(m['base'], name, row), 'NOT_RECEIPT_ONLY')
    proof = {'schema': SCHEMA, 'full': full, 'cipher': cipher_sha, 'before': digest(before),
             'after': digest(target(before, name, row)), 'receipt': raw.decode('ascii')}
    with tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP')) as folder:
        data = Path(folder) / 'receipt'
        ck.atomic_json(data, proof)
        with ck.secret_pipe(publication.secret()) as fd:
            ck.encrypt_gzip_file(data, SIDE, fd)
    ck.atomic_json(EXPECTED, {'blob': ck.file_sha(SIDE), 'body': digest(proof), 'full': full,
                              'source_after': digest(m['target'])})
    return PREFIX + full


def unseal():
    require(SIDE.is_file() and not SIDE.is_symlink() and 0 < SIDE.stat().st_size <= 8192, 'SIZE')
    with tempfile.TemporaryDirectory(dir=os.environ.get('RUNNER_TEMP')) as folder:
        data = Path(folder) / 'receipt'
        publication.decrypt(SIDE, data)
        raw = read(data, 4096)
    proof = json.loads(raw)
    require(ck.canonical(proof) == raw and set(proof) ==
            {'schema', 'full', 'cipher', 'before', 'after', 'receipt'} and proof['schema'] == SCHEMA, 'SCHEMA')
    return proof


def verify(day, hit, matched):
    full = key(day)
    require(hit == 'true' and matched == PREFIX + full, 'READBACK')
    expected = json.loads(read(EXPECTED))
    require(expected['full'] == full and expected['blob'] == ck.file_sha(SIDE), 'BLOB')
    proof = unseal()
    require(proof['full'] == full and digest(proof) == expected['body'] and
            proof['cipher'] == ck.file_sha(CIPHER)
            and expected['source_after'] == digest(ck.snapshot_state(ROOT)), 'VERIFY')
    publication.require_remote_base(full)
    return True


def check_target(manifest):
    expected = os.environ.get('G11_RECEIPT_EVIDENCE')
    if expected:
        require(ROW.is_file() and sha(read(ROW)) == expected, 'RECOVERY_EVIDENCE')
    if not ROW.exists():
        return
    entry = json.loads(read(ROW))
    require(manifest['base_key'] == entry['full'] and manifest['base_cipher_sha256'] == entry['cipher']
            and manifest['target']['files'].get(entry['name']) == entry['row'], 'REPLAY_REMOVED_RECEIPT')


def workflow_restore(base_key):
    if os.environ.get('G11_RECEIPT_READER') != '1':
        return
    guard_latest(base_key)
    match = re.fullmatch(FULL, base_key)
    if not match:
        return
    day, run = match.groups()
    # MORNING and NIGHT can publish a complete checkpoint under the same
    # suffix, but cannot have this run's successful critical LIVE capture.
    state = json.loads((ROOT / 'relay-state.json').read_bytes())
    if ((state.get('CRITICAL') or {}).get('LAST_CRITICAL_RUN_ID') != run
            or state.get('OPERATIONAL_DATE_JST') != day or state.get('MORNING_COMPLETE') is not True):
        require(os.environ.get('G11_RECEIPT_HIT') != 'true', 'NON_LIVE')
        return
    # A staged upload is insufficient. Only a separate successful commit
    # step, after exact remote decryption, can supersede the ordinary save.
    if not receipt_committed(run, day):
        return
    require(os.environ.get('G11_RECEIPT_HIT') == 'true', 'MISSING')
    restore(base_key, pending=bool(os.environ.get('G11_RECEIPT_PENDING')))
    os.environ['G11_RECEIPT_EVIDENCE'] = sha(read(ROW))
    if os.environ.get('GITHUB_ENV'):
        with open(os.environ['GITHUB_ENV'], 'a') as env:
            env.write('G11_RECEIPT_EVIDENCE=' + sha(read(ROW)) + '\n')


def restore(base_key, pending=False):
    match = re.fullmatch(FULL, base_key)
    if not match:
        return
    day, run = match.groups()
    if os.environ.get('G11_RECEIPT_HIT') != 'true':
        require(not receipt_committed(run, day), 'MISSING')
        return
    require(os.environ.get('G11_RECEIPT_MATCHED') == PREFIX + base_key, 'CACHE_MISMATCH')
    proof = unseal()
    require(proof['full'] == base_key and proof['cipher'] == ck.file_sha(CIPHER), 'BASE_CIPHER')
    saved = json.loads(read(OUT / 'base-inventory.json', ck.INDEX_LIMIT))
    before = ck.validate_inventory(saved['inventory'])
    require(saved['schema'] == ck.DELTA_SCHEMA and proof['before'] == digest(before), 'BASE_INDEX')
    receipt = json.loads(proof['receipt'])
    name, raw, row = evidence(day, receipt['site_payload_sha256'], receipt['site_get_sha256'])
    require(proof['receipt'].encode() == raw and digest(target(before, name, row)) == proof['after'], 'TARGET')
    entry = {'name': name, 'row': row, 'full': base_key, 'cipher': proof['cipher']}
    ck.atomic_json(ROW, entry)
    if pending:
        print('G11_LIVE_RECEIPT=CHECK_CUMULATIVE_BEFORE_REPLAY')
        return
    path = ROOT / name
    require(not os.path.lexists(path) and all(not p.is_symlink() for p in path.parents), 'COLLISION')
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        tmp = Path(folder) / 'accepted'
        with tmp.open('xb') as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    require(read(path) == raw and path.stat().st_mode & 0o7777 == row['mode'], 'RESTORE')
    print('G11_LIVE_RECEIPT=RESTORED_EXACT')


def api(path):
    require(os.environ.get('GITHUB_REPOSITORY') == REPO and
            os.environ.get('GITHUB_REF') == 'refs/heads/main', 'REPOSITORY')
    for attempt in range(2):
        try:
            result = subprocess.run(['gh', 'api', 'repos/' + REPO + '/actions/' + path],
                                    env={k: os.environ[k] for k in ('PATH', 'HOME', 'GH_TOKEN')},
                                    capture_output=True, check=True, timeout=8)
            return json.loads(result.stdout)
        except (subprocess.SubprocessError, json.JSONDecodeError):
            if attempt:
                raise
            time.sleep(2)


def receipt_committed(run, day):
    """A cache miss alone cannot establish that the prior writer used no receipt."""
    jobs = api(f'runs/{run}/attempts/1/jobs?per_page=100')
    require(jobs['total_count'] == len(jobs['jobs']) > 0, 'INCOMPLETE_HISTORY')
    source = [j for j in jobs['jobs'] if j['name'] in ('runtime', 'LIVE-predeadline-', 'LIVE-predeadline-' + day)]
    require(len(source) == 1, 'SOURCE_JOB')
    job = source[0]
    require(job['run_id'] == int(run) and job['run_attempt'] == 1 and job['head_branch'] == 'main'
            and job['workflow_name'] in ('runtime sync', 'LIVE-predeadline-' + day, 'LIVE-predeadline-',
                                         'LIVE-auto-' + day, 'LIVE-auto-')
            and job['status'] == 'completed', 'SOURCE_HISTORY')
    save = [s for s in job['steps'] if s['name'] == 'Persist complete state before publication']
    require(len(save) == 1, 'SOURCE_HISTORY')
    steps = [s for s in job['steps'] if s['name'] == COMMIT_STEP]
    require(len(steps) <= 1, 'AMBIGUOUS_HISTORY')
    if not steps:
        require(not any(s['name'] == 'Seal the additional LIVE receipt' for s in job['steps']),
                'INCOMPLETE_RECEIPT_HISTORY')
        return False
    require(steps[0]['conclusion'] in ('success', 'skipped', 'cancelled', 'failure'), 'HISTORY')
    if steps[0]['conclusion'] == 'success':
        require(save[0]['conclusion'] == 'success', 'SOURCE_HISTORY')
    return steps[0]['conclusion'] == 'success'


def guard_latest(base_key):
    """Reject orphaned receipt checkpoints. An older early delta is insufficient."""
    from urllib.parse import urlencode
    rows = api('caches?' + urlencode({'key': PREFIX, 'ref': 'refs/heads/main',
                                     'per_page': 100, 'sort': 'created_at', 'direction': 'desc'}))
    require(isinstance(rows['actions_caches'], list), 'CACHE_LIST')
    selected = re.fullmatch(r'g11-state-v4-(critical|published)-(20\d\d-\d\d-\d\d)-(\d+)(?:-\d+-checkpoint)?',
                            base_key)
    if not selected:
        selected = re.fullmatch(r'g11-state-(v3)-(20\d\d-\d\d-\d\d)-(\d+)', base_key)
    for row in rows['actions_caches']:
        m = re.fullmatch(PREFIX + FULL, row['key'])
        if not m or row['ref'] != 'refs/heads/main':
            continue
        day, run = m.groups()
        requested = os.environ.get('G11_RECEIPT_DAY')
        if requested and day > requested:
            continue
        require(selected and ((selected[2], int(selected[3])) > (day, int(run))
                or (selected[2] == day and selected[3] == run and selected[1] == 'published'
                    and base_key in (m[0][len(PREFIX):], 'g11-state-v4-published-' + day + '-' + run))),
                'ORPHANED_RECEIPT')


def set_output(value):
    with open(os.environ['GITHUB_OUTPUT'], 'a') as dest:
        dest.write(value + '\n')


def main(mode, day):
    env = os.environ
    if mode == 'modes':
        record_modes(day)
    elif mode == 'inspect':
        require('G11_PRIVATE_REPO_TOKEN' not in env and 'GH_TOKEN' not in env
                and 'ACTIONS_ID_TOKEN_REQUEST_TOKEN' not in env, 'INSPECTION_SCOPE')
        inspect_full(day, fd=3)
    elif mode == 'seal':
        ack = env['G11_EXTRA_FEED']
        require(re.fullmatch('[a-f0-9]{64}', ack) and
                read(OUT / 'hot-delta-accepted', 65) == (ack + '\n').encode(), 'ACK_BINDING')
        proof = json.loads(read(OUT / 'compact-publication-proof.json'))
        publication.authorize(proof, day, env['GITHUB_RUN_ID'], datetime.now(publication.JST))
        require_inspected(day)
        set_output('key=' + seal(day))
    elif mode == 'verify':
        if verify(day, env['G11_RECEIPT_HIT'], env['G11_RECEIPT_MATCHED']):
            set_output('verified=true')
            print('G11_LIVE_RECEIPT=EXACT_REMOTE_READBACK')
    else:
        raise ValueError('G11_LIVE_RECEIPT_MODE')


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except Exception as error:
        reason = str(error) if re.fullmatch('G11_[A-Z0-9_]+', str(error)) else type(error).__name__
        print('G11_LIVE_RECEIPT=KEEP_FULL REASON=' + reason)
        sys.exit(1)
