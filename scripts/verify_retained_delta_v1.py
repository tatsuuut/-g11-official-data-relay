"""Offline, disposable restore trial. No writes to the relay, caches or site."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

import encrypt_runtime_state_v1 as checkpoint
from extract_runtime_state_v1 import extract_complete_state


class Refused(Exception):
    pass


def need(ok, code):
    if not ok:
        raise Refused(code)


def emit(label, **data):
    print('RETAINED_' + label, json.dumps(data, sort_keys=True), flush=True)


def signed(path, key):
    def select(items):
        obj = dict(items)
        need(len(obj) == len(items), 'DUPLICATE_FIELD')
        return obj
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= checkpoint.INDEX_LIMIT,
         'RECORD')
    data = json.loads(path.read_bytes(), object_pairs_hook=select)
    value = data.pop(key)
    need(hashlib.sha256(checkpoint.canonical(data)).hexdigest() == value, 'RECORD_DIGEST')
    data[key] = value
    return data


def digest(data):
    return hashlib.sha256(checkpoint.canonical(data)).hexdigest()


def summarize(inv, day):
    files = inv['files']
    groups, totals, p3, seen = Counter(), Counter(), [], set()
    duplicate = 0
    for name, item in sorted(files.items()):
        size = item['size']
        if item['sha256'] in seen:
            duplicate += size
        seen.add(item['sha256'])
        if name.startswith('store/g11/p3-true-only-v2/'):
            tag = 'p3_today' if name.startswith('store/g11/p3-true-only-v2/' + day + '/') else 'p3_other'
            if name.endswith('.py.bin'):
                p3.append((item['sha256'], size))
        elif name.startswith('daily-runtime/'):
            tag = 'retained_runtime'
        elif name.startswith('store/snapshots/'):
            tag = 'snapshots'
        elif name.startswith('store/g11/wild-pack'):
            tag = 'wild_pack'
        elif name.startswith('store/g11/'):
            tag = 'other_g11'
        elif name.startswith('store/'):
            tag = 'other_store'
        else:
            tag = 'other'
        groups[tag] += 1
        totals[tag] += size
    emit('LOGICAL', files=len(files), total=sum(totals.values()), sizes=dict(totals),
         counts=dict(groups), identical_bytes=duplicate, shared_numeric_bytes=sum(n for k,n in p3)
         - sum(dict(p3).values()), numeric_files=len(p3))


def records(root, inv, day):
    folder = root/'daily-runtime'/day
    a = signed(folder/'authority.json', 'authority_sha256')
    need(a.get('schema') == 'G11_DAILY_RUNTIME_AUTHORITY_V1' and a.get('immutable') is True
         and a['operational_date_jst'] == day and re.fullmatch('[0-9a-f]{40}', a['runtime_source_sha']),
         'AUTHORITY')
    def bound(d):
        return (d['operational_date_jst'] == day and d['authority_sha256'] == a['authority_sha256']
                and d['runtime_source_sha'] == a['runtime_source_sha'])
    counts = []
    for phase in ['MORNING', 'PREDEADLINE']:
        known = {}
        for p in (folder/'bindings'/phase).glob('*.json'):
            d = signed(p, 'binding_sha256')
            need(bound(d) and d.get('schema') == 'G11_DAILY_PHASE_AUTHORITY_BINDING_V1'
                 and d['phase'] == phase and type(d.get('executed')) is bool
                 and (phase != 'MORNING' or d['executed']) and d['binding_sha256'] == p.stem, 'BINDING')
            for name, sha in d['lock_files'].items():
                need(inv['files']['store/'+name]['sha256'] == sha and known.get(name,sha) == sha, 'LOCK')
                known[name] = sha
        need(known, 'EMPTY_BINDING')
        directory = 'store/snapshots/'+phase.lower()+'/'
        need(all(k[6:] in known for k in inv['files'] if k.startswith(directory)
                 and k.endswith('.json') and '/' not in k[len(directory):]), 'UNKNOWN_SNAPSHOT')
        counts.append(len(known))
        if phase == 'MORNING':
            prefix = 'g11/p3-true-only-v2/' + day + '/'
            pinned = {k:v for k,v in known.items() if k.startswith(prefix)}
            actual = {k[6:]:v['sha256'] for k,v in inv['files'].items() if k.startswith('store/'+prefix)}
            need(actual == pinned and len(pinned) == 21, 'P3_BINDING')
    receipts = {}
    for p in (folder/'delivery/PREDEADLINE').glob('*.json'):
        d = signed(p, 'receipt_sha256')
        need(bound(d) and d.get('schema') == 'G11_DAILY_SITE_DELIVERY_RECEIPT_V1'
             and d['phase'] == 'PREDEADLINE' and d['http_success'] is True
             and d['site_get_readback'] == 'PASS' and d['site_payload_sha256'] == p.stem
             and all(re.fullmatch('[a-f0-9]{64}', d[k]) for k in ('site_get_sha256','site_payload_sha256')),
             'RECEIPT')
        receipts[p.stem] = d['receipt_sha256']
    return counts, receipts


def receipt_growth(before, after):
    need(before.items() <= after.items(), 'RECEIPT_REGRESSION')
    return len(after) - len(before)


def pack_check(root, manifest, path):
    # New local test key, unrelated to either the source backup or production secrets.
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        plain, sealed = Path(temp)/'input.tgz', Path(temp)/'local.gpg'
        checkpoint.write_delta(root, manifest, plain)
        secret = secrets.token_hex(32).encode() + b'\n'
        with checkpoint.secret_pipe(secret) as fd:
            checkpoint.encrypt_gzip_file(plain, sealed, fd)
        with checkpoint.secret_pipe(secret) as fd:
            result = subprocess.run(['gpg', '--batch', '--yes', '--pinentry-mode', 'loopback',
                '--passphrase-fd', str(fd), '--decrypt', '--output', str(path), str(sealed)],
                pass_fds=(fd,), capture_output=True, check=False)
        need(result.returncode == 0 and checkpoint.file_sha(plain) == checkpoint.file_sha(path), 'LOCAL_VERIFY')
        return sealed.stat().st_size


def information(path, day, run):
    return checkpoint.inspect_delta(path, day=day, checkpoint_key=f'g11-state-v4-critical-{day}-{run}')


def verify_scope(manifest, base_key, source, run):
    need(manifest['base_key'] == base_key and manifest['run_id'] == run
         and manifest['base_cipher_sha256'] == source['base_cipher_sha256']
         and manifest['base'] == source['base'], 'BASE_SCOPE')


def trial(phase, archive, cipher, lab, day, run, base_key):
    lab = Path(lab)
    need(lab.is_dir() and not lab.is_symlink() and lab.stat().st_mode & 0o077 == 0, 'LAB')
    need(re.fullmatch('20[0-9]{2}-[0-9]{2}-[0-9]{2}', day), 'DAY')
    need(re.fullmatch('[1-9][0-9]+',run) and re.fullmatch(
         'g11-state-v4-published-'+re.escape(day)+'-[1-9][0-9]*',base_key)
         and int(base_key.rsplit('-',1)[1]) < int(run), 'SCOPE')
    early = lab/'early.tgz'
    if phase == 'early':
        info = information(archive, day, run)
        verify_scope(info, base_key, info, run)
        need(not early.exists(), 'EARLY_REUSED')
        shutil.copyfile(archive, early)
        emit('EARLY', changed=len(info['changed']), files=len(info['target']['files']))
        return
    need(phase in ('before','final','base'), 'PHASE')
    initial = information(early, day, run)
    verify_scope(initial, base_key, initial, run)
    with tempfile.TemporaryDirectory(dir=lab) as temp:
        root = Path(temp)/'retained'
        # Parent remains private. Match the relay's post-extraction directory modes.
        old = os.umask(0o022)
        try:
            extract_complete_state(archive, root)
        finally:
            os.umask(old)
        if phase != 'base':
            out = lab/(phase+'.tgz')
            need(not out.exists(), 'EXISTING_PHASE')
            m = checkpoint.delta_manifest(root, initial['base'], base_key, initial['base_cipher_sha256'])
            verify_scope(m, base_key, initial, run)
            if phase == 'final':
                summarize(m['target'], day)
            n = pack_check(root,m,out)
            need(information(out,day,run) == m, 'DIFF')
            checkpoint.atomic_json(lab/(phase+'.json'), dict(phase=phase, day=day, run=run,
                                   archive=checkpoint.file_sha(out), target=digest(m['target'])))
            emit('LAYER', stage=phase, changed=len(m['changed']), encrypted_bytes=n)
            return
        need(checkpoint.file_sha(cipher) == initial['base_cipher_sha256']
             and checkpoint.snapshot_state(root) == initial['base'], 'RESTORED_BASE')
        prior, receipts = records(root, initial['base'], day)
        emit('BASE', bound_files=prior, receipts=len(receipts))
        def bindings(inv, phase):
            prefix = 'daily-runtime/' + day + '/bindings/' + phase + '/'
            return {n: row['sha256'] for n,row in inv['files'].items() if n.startswith(prefix)}
        morning = bindings(initial['base'], 'MORNING')
        known = bindings(initial['base'], 'PREDEADLINE')
        added = []
        for name in ('early', 'before', 'final'):
            path = lab/(name+'.tgz')
            part = information(path,day,run)
            verify_scope(part, base_key, initial, run)
            if name != 'early':
                proof = json.loads((lab/(name+'.json')).read_bytes())
                need(proof == dict(phase=name, day=day, run=run, archive=checkpoint.file_sha(path),
                                   target=digest(part['target'])), 'STAGE_IDENTITY')
            with tempfile.TemporaryDirectory(dir=temp) as tx:
                copy = Path(tx)/'trial'
                # Disposable read-only replicas. apply_delta replaces files, never edits shared bytes.
                shutil.copytree(root, copy, copy_function=os.link)
                checkpoint.apply_delta(path,copy,day=day,checkpoint_key=part['checkpoint_key'],base_cipher=cipher)
                need(checkpoint.snapshot_state(copy) == part['target'], 'RESTORE')
                counts, latest = records(copy,part['target'],day)
                updated = bindings(part['target'], 'PREDEADLINE')
                need(morning == bindings(part['target'], 'MORNING') and
                     known.items() <= updated.items(), 'BINDING_REGRESSION')
                known = updated
                growth = receipt_growth(receipts,latest)
                added.append(growth)
                receipts = latest
                emit('RESTORED', stage=name, bound_files=counts, receipts=len(receipts), new=growth)
        need(checkpoint.snapshot_state(root) == initial['base'], 'BASE_MUTATION')
        need(added == [0,1,1], 'RECEIPT_TIMING')
        emit('COMPLETE', stages=3, separate_receipts=2, baseline_unchanged=True)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        stage, tar, source, work, date, rid, base = sys.argv[1:]
        trial(stage, Path(tar), Path(source), Path(work), date, rid, base)
    except Exception as exc:
        code = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        if type(exc) is ValueError and re.fullmatch('CHECKPOINT_DELTA_[A-Z_]+',str(exc)):
            code = str(exc)
        print('RETAINED_STOP=' + code, flush=True)
        sys.exit(1)
