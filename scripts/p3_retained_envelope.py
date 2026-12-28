"""Isolated single-envelope P3 storage test. Never feed this envelope to a relay."""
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
import stat
import encrypt_runtime_state_v1 as ck
from extract_runtime_state_v1 import extract_complete_state
import p3_vault as v

P3 = Path('store/g11') / v.ROOT
DAY = '2026-12-28'


class Hold(Exception):
    pass


def insist(ok, name):
    if not ok:
        raise Hold(name)


def emit(tag, **values):
    print('PACKED_TRIAL_'+tag,json.dumps(values,sort_keys=True),flush=True)


def digest(obj):
    return hashlib.sha256(ck.canonical(obj)).hexdigest()


def unpack(tgz, root):
    old = os.umask(0o022)
    try:
        extract_complete_state(tgz,root)
    finally:
        os.umask(old)


def stage(root, package, day, source_index):
    source = root / P3
    stash = package / 'numeric-vault'
    package.mkdir(mode=0o700)
    pins = {}
    for path in sorted(source.iterdir()):
        if (path.is_dir() and re.fullmatch(r'20\d\d-\d\d-\d\d',path.name)
                and {x.name for x in path.iterdir()} == v.FILES):
            result = v.pack(path,stash,root/'daily-runtime' if path.name==day else None)
            insist(result['new_days']==1 and path.name in result['pins'],'STORAGE')
            pins.update(result['pins'])
    insist(day in pins,'DAY_NOT_PACKED')
    v.check(stash,pins.items())
    # Only the disposable extraction can be linked. It stays immutable until both
    # writers finish. No link appears twice in either individual tar stream.
    def ignore(folder, names):
        return set(pins) if Path(folder)==source else set()
    shutil.copytree(root,package/'remaining-state',copy_function=os.link,ignore=ignore)
    index={'format':'P3_COMPLETE_ENVELOPE_TRIAL_V1','day':day,'pins':pins,
           'target_sha256':digest(source_index)}
    ck.atomic_json(package/'index.json',index)
    return index


def reassemble(package, reference):
    insist({f.name for f in package.iterdir()}=={'index.json','remaining-state','numeric-vault'},'PACKAGE')
    raw=v.metadata(package/'index.json')
    index=v.parse(raw)
    insist(raw==ck.canonical(reference) and index['format']=='P3_COMPLETE_ENVELOPE_TRIAL_V1','INDEX')
    insist(stat.S_IMODE((package/'index.json').lstat().st_mode)==0o600,'INDEX_MODE')
    state=v.directory(package/'remaining-state')
    stash=v.directory(package/'numeric-vault')
    # The stock safe tar reader normalizes directory modes during extraction.
    # Re-establish the vault's private directory policy inside the private lab.
    for base,dirs,files in os.walk(stash):
        for name in dirs:
            insist(stat.S_ISDIR((Path(base)/name).lstat().st_mode),'NOT_DIRECTORY')
        os.chmod(base,0o700)
        for name in files:
            entry=(Path(base)/name).lstat()
            insist(stat.S_ISREG(entry.st_mode) and stat.S_IMODE(entry.st_mode)==0o600
                   and entry.st_nlink==1,'PRIVATE_FILE')
    with v.vault(stash) as directory:
        pins=index['pins']
        insist(index['day'] in pins and set(pins)=={f.name for f in (directory/'days').iterdir()}
               and not any((directory/'pending').iterdir()),'DAY_SET')
        numeric=set()
        for d,pin in pins.items():
            table=v.record(directory,d,pin)
            numeric.update(table['files'][name]['sha256'] for name in v.BINS)
            insist(not os.path.lexists(state/P3/d),'CONFLICT')
        insist(numeric=={f.name for f in (directory/'objects').iterdir()},'OBJECT_SET')
    with tempfile.TemporaryDirectory(dir=package) as scratch:
        into=Path(scratch)
        v.check(stash,index['pins'].items(),into)
        for d in sorted(index['pins']):
            final=state/P3/d
            insist(not os.path.lexists(final),'CONFLICT')
            (into/v.ROOT/d).rename(final)
    current=v.scan(state/P3/index['day'],state/'daily-runtime')
    insist(len(current['files'])==21,'CURRENT')
    result=ck.snapshot_state(state)
    insist(digest(result)==index['target_sha256'],'RESTORE')
    return result


def compare(lab, original_cipher):
    password=secrets.token_hex(32).encode()+b'\n'
    baseline=lab/'baseline.gpg'
    envelope=lab/'packed.gpg'
    with tempfile.TemporaryDirectory(dir=lab) as temp:
        src=Path(temp)/'source'
        unpack(lab/'input.tgz',src)
        (lab/'input.tgz').unlink()
        inventory=ck.snapshot_state(src)
        # Temporary runner only. Source + staged shared data and ciphertext must fit.
        insist(shutil.disk_usage(lab).free>10_000_000_000,'STAGING_CAPACITY')
        state = v.parse(v.metadata(src/'relay-state.json'))
        insist(state.get('OPERATIONAL_DATE_JST') == DAY and state.get('MORNING_COMPLETE') is True
               and state['CRITICAL']['LAST_CRITICAL_RUN_ID'] == '52224964764'
               and state['CRITICAL']['POST_DEADLINE_GENERATION'] == 0, 'SOURCE_RUN')
        p3 = [v for k,v in inventory['files'].items() if k.startswith(P3.as_posix()+'/')]
        insist(len(p3)==438 and sum(row['size'] for row in p3)==8381992397,'P3_LAYOUT')
        emit('SOURCE', files=len(inventory['files']), bytes=sum(row['size'] for row in inventory['files'].values()))
        with ck.secret_pipe(password) as fd:
            ck.encrypt(src,baseline,passphrase_fd=fd)
        previous=baseline.stat().st_size
        emit('BASELINE',bytes=previous,original_cipher=original_cipher)
        baseline.unlink()
        package=Path(temp)/'packed'
        record=stage(src,package,DAY,inventory)
        insist(len(record['pins'])==17,'DAYS')
        with ck.secret_pipe(password) as fd:
            ck.encrypt(package,envelope,passphrase_fd=fd)
        insist(ck.snapshot_state(src)==inventory,'SOURCE_CHANGE')
        actual=envelope.stat().st_size
        emit('STORED',bytes=actual,days=len(record['pins']))
    # No raw source paths or staging vault remain. Only the new local ciphertext
    # and the independently measured reference are available to the reader.
    with tempfile.TemporaryDirectory(dir=lab) as temp:
        restored=Path(temp)/'restored'
        tgz=Path(temp)/'verify.tgz'
        with ck.secret_pipe(password) as fd:
            ok=subprocess.run(['gpg','--batch','--yes','--pinentry-mode','loopback',
                '--passphrase-fd',str(fd),'--decrypt','--output',str(tgz),str(envelope)],
                pass_fds=(fd,),capture_output=True,check=False)
        insist(ok.returncode==0,'AUTH')
        unpack(tgz,restored)
        tgz.unlink()
        envelope.unlink()
        insist(shutil.disk_usage(lab).free>6_200_000_000,'RESTORE_CAPACITY')
        result=reassemble(restored,record)
        insist(result==inventory,'ORIGINAL_MISMATCH')
        emit('COMPLETE',files=len(result['files']),directories=len(result['directories']),
             original_repacked=previous,packed=actual,bytes_saved=previous-actual,day_bound=True)


if __name__=='__main__':
    os.umask(0o077)
    try:
        folder=v.private_folder(sys.argv[1])
        insist(folder.name=='trial' and folder.parent==Path(os.environ['RUNNER_TEMP']),'ROOT')
        compare(folder,int(sys.argv[2]))
    except Exception as err:
        code=str(err) if isinstance(err,(Hold,v.Invalid)) and re.fullmatch('[A-Za-z0-9_ ]{1,64}',str(err)) else type(err).__name__
        print('PACKED_TRIAL_STOP='+code,flush=True)
        sys.exit(1)
