"""Same-archive P3 numeric reuse for authenticated, daytime relay checkpoints.

No cross-cache dependency. Only complete older sets of the six V2 numeric
members can refer to today's ordinary files. Rebuild private regular copies
inside the unpublished extraction tree. Do not evaluate model code.
"""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat

INDEX = '.g11-p3-shared-v1.json'
SCHEMA = 'G11_P3_SHARED_NUMERIC_V1'
ROOT = Path('store/g11/p3-true-only-v2')
NAMES = {f'{phase}_tactical_{role}.py.bin':f'{phase}_true_{role}'.upper()
         for phase in ('morning','pre_race') for role in ('head','second','third')}
MAX_DAYS = 64
LIMIT = 96 * 1024 * 1024


def require(valid):
    if not valid:
        raise ValueError('P3_SHARED_INVALID')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def daykey(value):
    require(type(value) is str and date.fromisoformat(value).isoformat() == value)
    return value


def meta(path, maximum=2*1024*1024):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0 < info.st_size <= maximum)
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read(path, *, exact=False, signature=None, maximum=2*1024*1024):
    def unique(pairs):
        result=dict(pairs)
        require(len(result)==len(pairs))
        return result
    meta(path,maximum)
    raw=path.read_bytes()
    value=json.loads(raw,object_pairs_hook=unique)
    require(type(value) is dict)
    if exact:
        require(canonical(value)==raw)
    if signature:
        require(value.pop(signature)==sha(canonical(value)))
    return value


def numeric(root, day):
    folder=root/ROOT/daykey(day)
    require(stat.S_ISDIR(folder.lstat().st_mode))
    m=read(folder/'manifest.json',signature='CONTENT_SHA256')
    require(m['SCHEMA']=='G11_P3_TRUE_ONLY_MODELS_V2' and m['OPERATIONAL_DATE_JST']==day
            and set(m['MODELS'])==set(NAMES.values()))
    items={}
    for name,role in NAMES.items():
        obj=m['MODELS'][role]['NUMERIC_DATA']
        require(obj['FILE']==name and type(obj['BYTES']) is int and 0<obj['BYTES']<=LIMIT
                and re.fullmatch('[0-9a-f]{64}',obj['SHA256']))
        items[name]=(obj['BYTES'],obj['SHA256'])
    return items


def check_day(root, day):
    for path in (root/'store',root/'store/g11',root/ROOT):
        require(stat.S_ISDIR(path.lstat().st_mode))
    relay=read(root/'relay-state.json')
    require(relay['OPERATIONAL_DATE_JST']==day and relay['MORNING_COMPLETE'] is True)
    base=root/'daily-runtime'/daykey(day)
    authority=read(base/'authority.json',signature='authority_sha256')
    require(authority['immutable'] is True and authority['operational_date_jst']==day
            and authority['schema']=='G11_DAILY_RUNTIME_AUTHORITY_V1')
    binding,=list((base/'bindings/MORNING').iterdir())
    morning=read(binding,signature='binding_sha256',maximum=16*1024*1024)
    require(morning['schema']=='G11_DAILY_PHASE_AUTHORITY_BINDING_V1'
            and binding.name==sha(canonical(morning))+'.json'
            and morning['authority_sha256']==sha(canonical(authority))
            and morning['runtime_source_sha']==authority['runtime_source_sha']
            and morning['operational_date_jst']==day and morning['executed'] is True
            and morning['phase']=='MORNING')
    prefix=(ROOT/day).relative_to('store').as_posix()+'/'
    items=numeric(root,day)
    locks=morning['lock_files']
    require(locks[prefix+'manifest.json']==sha((root/ROOT/day/'manifest.json').read_bytes()))
    for name,(_,digest) in items.items():
        require(locks[prefix+name]==digest)
    return items


def verified_file(path, item):
    identity=meta(path,LIMIT)
    require(identity[3]==item[0] and stat.S_IMODE(identity[2]) in (0o600,0o640,0o644))
    hasher=hashlib.sha256()
    with path.open('rb') as inp:
        for block in iter(lambda:inp.read(1024*1024),b''):
            hasher.update(block)
    require(hasher.hexdigest()==item[1])
    require(identity==meta(path,LIMIT))
    return identity


def plan(root, day, work):
    """Make GNU tar arguments and a post-write source-stability check."""
    require(not os.path.lexists(root/INDEX) and not os.path.lexists(work/INDEX))
    base=root/'daily-runtime'/daykey(day)
    binding,=list((base/'bindings/MORNING').iterdir())
    evidence=(root/'relay-state.json',root/ROOT/day/'manifest.json',
              base/'authority.json',binding)
    original={path:meta(path,LIMIT) for path in evidence}
    items=check_day(root,day)
    original.update({root/ROOT/day/name:verified_file(root/ROOT/day/name,item)
                     for name,item in items.items()})
    rows={}
    for saved in sorted((root/ROOT).iterdir(),reverse=True):
        if len(rows)>=MAX_DAYS:
            break
        if saved.name>=day or not re.fullmatch(r'20\d\d-\d\d-\d\d',saved.name):
            continue
        try:
            manifest=saved/'manifest.json'
            stamp=meta(manifest)
            if numeric(root,saved.name)!=items:
                continue
            paths={saved/name:verified_file(saved/name,item) for name,item in items.items()}
            row={}
            for name in NAMES:
                info=paths[saved/name]
                mode=stat.S_IMODE(info[2])
                require(mode in (0o600,0o640,0o644) and 0<=info[4]//1_000_000_000<2**34)
                row[name]=[mode,info[4]//1_000_000_000]
        except (KeyError,ValueError,OSError,TypeError,OverflowError):
            # Keep this entire day in the ordinary archive.
            continue
        original[manifest]=stamp
        original.update(paths)
        rows[saved.name]=row
    require(rows)
    index={'schema':SCHEMA,'day':day,'rows':rows,'numeric_sha256':sha(canonical(items))}
    with (work/INDEX).open('xb') as out:
        out.write(canonical(dict(index,sha256=sha(canonical(index)))))
    (work/INDEX).chmod(0o600)
    original[work/INDEX]=meta(work/INDEX)
    prefix=['--anchored','--no-wildcards']
    for saved in rows:
        prefix.extend('--exclude=./'+(ROOT/saved/name).as_posix() for name in NAMES)
    def confirm():
        require(list((base/'bindings/MORNING').iterdir())==[binding])
        require(not os.path.lexists(root/INDEX))
        require(all(meta(path,LIMIT)==identity for path,identity in original.items()))
        print('G11_SHARED_P3_WRITTEN DAYS=%d FILES=%d BYTES=%d' % (
            len(rows),len(rows)*len(NAMES),len(rows)*sum(x[0] for x in items.values())), flush=True)
    return prefix,['-C',str(work.resolve()),INDEX],confirm


def rehydrate(root):
    """Never follow a reference path from metadata or overwrite any member."""
    marker=root/INDEX
    require(stat.S_IMODE(marker.lstat().st_mode)==0o600)
    index=read(marker,exact=True,signature='sha256')
    require(set(index)=={'schema','day','rows','numeric_sha256'} and index['schema']==SCHEMA)
    day=daykey(index['day'])
    rows=index['rows']
    require(type(rows) is dict and 0<len(rows)<=MAX_DAYS)
    items=check_day(root,day)
    require(sha(canonical(items))==index['numeric_sha256'])
    for name,item in items.items():
        verified_file(root/ROOT/day/name,item)
    for saved,row in rows.items():
        require(daykey(saved)<day and type(row) is dict and set(row)==set(NAMES)
                and numeric(root,saved)==items)
        for name in NAMES:
            mode,mtime=row[name]
            require(type(row[name]) is list and type(mode) is int and mode in (0o600,0o640,0o644)
                    and type(mtime) is int and 0<=mtime<2**34
                    and not os.path.lexists(root/ROOT/saved/name))
    for saved,row in rows.items():
        for name,item in items.items():
            path=root/ROOT/saved/name
            mode,mtime=row[name]
            with (root/ROOT/day/name).open('rb') as src,path.open('xb') as dst:
                shutil.copyfileobj(src,dst,1024*1024)
                os.fchmod(dst.fileno(),mode)
            os.utime(path,(mtime,mtime))
            verified_file(path,item)
    marker.unlink()
    print('G11_SHARED_P3_RESTORED DAYS=%d FILES=%d' % (len(rows),len(rows)*len(NAMES)),flush=True)
