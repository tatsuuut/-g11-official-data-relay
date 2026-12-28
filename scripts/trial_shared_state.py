"""One retained input. No network access, no inference and no production writes."""
import hashlib,json,os,secrets,shutil,sys,tempfile,time,subprocess
from pathlib import Path
import p3_shared_state_v1 as p
import encrypt_runtime_state_v1 as ck
from extract_runtime_state_v1 import extract_complete_state

DAY='2026-12-28'
def check(lab,original,rid,key):
    assert lab.name=='trial' and lab.parent==Path(os.environ['RUNNER_TEMP'])
    secret=secrets.token_hex(32).encode()+b'\n'
    full=lab/'new.tgz.gpg'
    os.umask(0o022)
    with tempfile.TemporaryDirectory(dir=lab) as folder:
        src=Path(folder)/'state'
        extract_complete_state(lab/'input.tgz',src)
        (lab/'input.tgz').unlink()
        gate=json.loads((src/'relay-state.json').read_bytes())['CRITICAL']
        assert gate['LAST_CRITICAL_RUN_ID']==rid and gate['POST_DEADLINE_GENERATION']==0
        before=ck.snapshot_state(src)
        times={n:int((src/n).stat().st_mtime) for n in before['files'] if n.endswith('.py.bin')}
        start=time.monotonic()
        with ck.secret_pipe(secret) as fd:
            subprocess.run(['bash','-c','exec 3<&'+str(fd)+'; exec python3 -B -S scripts/encrypt_runtime_state_v1.py "$@"','trial',
                            '--state-root',str(src),'--output',str(full)],pass_fds=(fd,),
                           env=dict(os.environ,G11_SHARE_P3_DAY=DAY),
                           check=True)
        assert ck.snapshot_state(src)==before
        print('SHARED_CHECK_WRITE',json.dumps(dict(original=original,new=full.stat().st_size,
              seconds=round(time.monotonic()-start,3),unchanged=True)),flush=True)
        assert full.stat().st_size < original*0.90
    # Reuse the exact authenticated prewarm reader that services WILD4.
    warm=lab/'test-warm'
    warm.mkdir(mode=0o700)
    start=time.monotonic()
    assert ck.prepare_warm_base(key,'g11-state-v4-critical-'+DAY+'-'+os.environ['GITHUB_RUN_ID'],
               secret=secret,folder=warm,cipher=full)==key
    after=warm/'g11-prewarm-base'
    assert (warm/'g11-prewarm-cipher.tgz.gpg').is_file()
    assert ck.snapshot_state(after)==before
    assert {n:int((after/n).stat().st_mtime) for n in times}==times
    assert not (after/p.INDEX).exists() and all((after/n).stat().st_nlink==1 for n in times)
    p.check_day(after,DAY)
    ck.save_base_inventory(after,lab/'check.json')
    assert json.loads((lab/'check.json').read_bytes())['inventory']==before
    print('SHARED_CHECK_DONE',json.dumps(dict(files=len(before['files']),directories=len(before['directories']),
          numeric=len(times),timing_equal=True,day_bound=True,all_data_equal=True,
          seconds=round(time.monotonic()-start,3))),flush=True)
if __name__=='__main__':
    try:
        check(Path(sys.argv[1]),int(sys.argv[2]),sys.argv[3],sys.argv[4])
    except Exception as err:
        import traceback
        lines=[str(x.lineno) for x in traceback.extract_tb(err.__traceback__) if x.filename.endswith(('_state.py','_v1.py'))]
        print('SHARED_CHECK_HOLD='+type(err).__name__+' LINES='+','.join(lines),flush=True)
        sys.exit(1)
