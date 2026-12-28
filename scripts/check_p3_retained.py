"""Read-only trial for a single authenticated retained archive. Aggregate results only."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

from extract_runtime_state_v1 import extract_complete_state
from encrypt_runtime_state_v1 import snapshot_state
from postprocess_delivery_v1 import verified_publication
from research_state_isolation_v1 import plan_deadlines
import p3_vault as v

DAY = '2026-12-28'


class Stop(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Stop(reason)


def emit(tag, **values):
    print('P3_RETAINED_' + tag, json.dumps(values,sort_keys=True), flush=True)


def size(inv):
    return sum(row['size'] for row in inv['files'].values())


def check(folder):
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        root = Path(tmp)
        state = root/'source'
        src = state/'store/g11'/v.ROOT
        authorities = state/'daily-runtime'
        archive = root/'owned'
        # Keep the whole test under a private parent with original member modes.
        os.umask(0o022)
        try:
            extract_complete_state(folder/'input.tgz',state)
        finally:
            os.umask(0o077)
        (folder/'input.tgz').unlink()
        inv = snapshot_state(src)
        need(len(inv['files']) == 438 and size(inv)==8381992397,'SOURCE_INVENTORY')
        eligible = [p for p in src.iterdir() if p.is_dir() and {x.name for x in p.iterdir()} == v.FILES
                    and re.fullmatch(r'20\d\d-\d\d-\d\d',p.name)]
        need((src/DAY) in eligible,'CURRENT_LAYOUT')
        # Only the day in scope can attest to the current runtime.
        now = datetime.now(timezone(timedelta(hours=9)))
        try:
            owner = json.loads((authorities/DAY/'authority.json').read_bytes())
            verified_publication(state,DAY,owner['authority_sha256'],now)
            deadlines = plan_deadlines(state,DAY)
            ok = (state/'research-isolation'/f'{DAY}.json').is_file() and now+timedelta(minutes=30)<max(deadlines.values())
            emit('PREVIOUS_DELIVERY',readback=True,midday=ok)
        except Exception:
            emit('PREVIOUS_DELIVERY',readback=False)
        emit('LAYOUT',eligible_days=len(eligible),other_files=len(inv['files'])-len(eligible)*len(v.FILES))
        days = {}
        input_size = added = total = 0
        for source in sorted(eligible, key=lambda p: (p.name!=DAY,p.name)):
            current = source.name == DAY
            trial = v.pack(source,archive,authorities if current else None)
            need(trial['new_days']==1 and len(trial['pins'])==1,'PACK')
            days.update(trial['pins'])
            added += trial['added_bin_bytes']
            total += trial['input_bin_bytes']
            subtotal = sum(inv['files'][source.name+'/'+f]['size'] for f in v.FILES)
            input_size += subtotal
            if current:
                need(trial['morning_binding_checked'] and len(trial['morning_evidence'])==1,'BINDING')
                need(subtotal==358581443,'TODAY')
                emit('BOUND',files=21,logical_bytes=subtotal)
        first = snapshot_state(archive)
        check_stored = v.check(archive,days.items())
        need(check_stored['files']==len(eligible)*21,'COUNT')
        retry = v.pack(src/DAY,archive,authorities)
        need(retry['new_days']==retry['added_bin_bytes']==0 and retry['pins']=={DAY:days[DAY]}
             and snapshot_state(archive)==first,'RETRY')
        emit('STORED',source_bytes=input_size,stored_bytes=size(first),numeric_input=total,
             numeric_stored=added,distinct_blobs=len(list((archive/'objects').iterdir())),second_write_bytes=0)
        checked = 0
        for day,pin in days.items():
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                target = Path(scratch)
                t0=time.monotonic()
                result = v.check(archive,[(day,pin)],target)
                duration = time.monotonic()-t0
                need(result['files']==21 and {x.name for x in (target/v.ROOT).iterdir()}=={day},'SCOPE')
                restored=snapshot_state(target/v.ROOT/day)
                need(restored==snapshot_state(src/day),'RESTORE')
                checked += result['files']
                if day==DAY:
                    binding = v.validate_binding(authorities,day,restored['files'])
                    need(binding['day']==day,'RESTORED_BINDING')
                    emit('TODAY_ONLY',original_bytes=size(restored),files=result['files'],
                         binding=True,restore_seconds=round(duration,3))
        need(snapshot_state(src)==inv and snapshot_state(archive)==first,'MUTATION')
        emit('DONE',files=checked,days=len(days),authority_days=1,days_without_authority_check=len(days)-1,
             saved_bytes=input_size-size(first),excluded_bytes=size(inv)-input_size,unchanged=True)


if __name__=='__main__':
    try:
        folder=v.private_folder(sys.argv[1])
        need(folder.name=='trial' and folder.parent==Path(os.environ['RUNNER_TEMP']),'ROOT')
        check(folder)
    except Exception as error:
        # No sensitive path, exception details, model content, pin or digest in logs.
        code = str(error) if type(error) in (Stop,v.Invalid) and re.fullmatch('[A-Za-z0-9_ ]{1,55}',str(error)) else type(error).__name__
        print('P3_RETAINED_HOLD='+code,flush=True)
        sys.exit(1)
