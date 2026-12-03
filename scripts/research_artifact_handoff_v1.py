"""Keep two authenticated encrypted copies of the current day's isolated research."""
import argparse
from datetime import date, datetime, timedelta
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import zipfile

import isolated_research_runner_v1 as worker
import research_state_isolation_v1 as isolation

REPO = worker.REPOSITORY
WORKFLOW = '.github/workflows/g11-isolated-live-research.yml'
LIMIT = 32 * 1024 * 1024
MAX_COPIES = 4  # Two proven, one upload, and room for one interrupted upload.
PREFIX = 'g11-isolated-research-handover-v1-'
require = isolation.require


def listing(day):
    require(date.fromisoformat(day).isoformat() == day and day >= '2026-12-03'
            and os.environ['GITHUB_REPOSITORY'] == REPO
            and os.environ['GITHUB_REF'] == 'refs/heads/main', 'RESEARCH_HANDOVER_SCOPE')
    name = PREFIX + day
    data = worker.gh_json(f'repos/{REPO}/actions/artifacts?name={name}&per_page=100')
    require(data['total_count'] == len(data['artifacts']), 'RESEARCH_HANDOVER_LIST_LIMIT')
    rows = []
    for row in data['artifacts']:
        if row['expired']:
            continue
        run = row['workflow_run']
        require(row['name'] == name and type(row['id']) is int and row['id'] > 0
                and type(run['id']) is int and run['id'] > 0 and run['head_branch'] == 'main'
                and str(run['repository_id']) == str(run['head_repository_id']) == os.environ['GITHUB_REPOSITORY_ID']
                and re.fullmatch(r'sha256:[0-9a-f]{64}', str(row.get('digest')))
                and 0 < row['size_in_bytes'] <= LIMIT + 65536, 'RESEARCH_HANDOVER_ARTIFACT')
        origin = worker.gh_json(f'repos/{REPO}/actions/runs/{run["id"]}')
        require(origin['head_branch'] == 'main' and origin['head_repository']['full_name'] == REPO
                and origin['path'] == WORKFLOW and origin['head_sha'] == run['head_sha']
                and origin['event'] in {'workflow_run', 'workflow_dispatch'}, 'RESEARCH_HANDOVER_ORIGIN')
        require(type(origin['run_attempt']) is int and origin['run_attempt'] >= 1, 'RESEARCH_HANDOVER_ATTEMPT')
        rows.append({**row, 'latest_attempt': origin['run_attempt']})
    return rows


def download(row, directory):
    directory.mkdir(exist_ok=False)
    archive = directory/'artifact.zip'
    # A just-created artifact can be listed before its zip is readable.
    # Retry only GitHub's exact 404, without weakening any byte checks below.
    for delay in (0, 2, 6):
        if delay:
            time.sleep(delay)
        with archive.open('wb') as out:
            try:
                subprocess.run(['gh', 'api', f'repos/{REPO}/actions/artifacts/{row["id"]}/zip'],
                               check=True, stdout=out, stderr=subprocess.PIPE, timeout=100)
                break
            except subprocess.CalledProcessError as exc:
                if b'(HTTP 404)' not in (exc.stderr or b'') or delay == 6:
                    raise
    require(archive.stat().st_size == row['size_in_bytes']
            and 'sha256:' + isolation.digest(archive) == row['digest'], 'RESEARCH_HANDOVER_ZIP')
    with zipfile.ZipFile(archive) as zipped:
        files = zipped.infolist()
        require(len(files) == 1 and files[0].filename == 'state.tgz.gpg'
                and 0 < files[0].file_size <= LIMIT, 'RESEARCH_HANDOVER_MEMBER')
        cipher = directory/'state.tgz.gpg'
        with cipher.open('xb') as out:
            out.write(zipped.read(files[0]))
    archive.unlink()
    return cipher


@lru_cache(maxsize=16)
def jobs_for_run(run):
    data = worker.gh_json(f'repos/{REPO}/actions/runs/{run}/jobs?filter=all&per_page=100')
    require(data['total_count'] == len(data['jobs']), 'RESEARCH_HANDOVER_ATTEMPT_LIST_LIMIT')
    return [j for j in data['jobs'] if j['name'] == 'saved-research']


def producer_job(row):
    jobs = jobs_for_run(row['workflow_run']['id'])
    if row['latest_attempt'] == 1:
        return next((j for j in jobs if j['run_attempt'] == 1), {})
    # Artifacts retain their original run ID on rerun. Match the API's own
    # creation time to exactly one uploader, never the latest attempt's job.
    created = datetime.fromisoformat(row['created_at'].replace('Z','+00:00'))
    matched = []
    for job in jobs:
        for step in job.get('steps', ()):
            if (step['name'] == 'Retain verified research independently of the cache'
                    and step.get('started_at') and step.get('completed_at')
                    and datetime.fromisoformat(step['started_at'].replace('Z','+00:00')) <= created
                    < datetime.fromisoformat(step['completed_at'].replace('Z','+00:00')) + timedelta(seconds=1)):
                matched.append(job)
    require(len(matched) == 1, 'RESEARCH_HANDOVER_ATTEMPT_AMBIGUOUS')
    return matched[0]


def generation(row):
    attempt = 1 if row['latest_attempt'] == 1 else producer_job(row)['run_attempt']
    require(type(attempt) is int and 1 <= attempt <= row['latest_attempt'], 'RESEARCH_HANDOVER_ATTEMPT')
    return (row['workflow_run']['id'], attempt)


def newest_first(rows):
    versions = [(generation(row), row) for row in rows]
    require(len({v for v, _ in versions}) == len(versions), 'RESEARCH_HANDOVER_DUPLICATE_GENERATION')
    return [row for _, row in sorted(versions, key=lambda item:item[0], reverse=True)]


def passed(job, name):
    return any(s['name'] == name and s['conclusion'] == 'success' for s in job.get('steps', ()))


READBACK_MARKER = 'Record successful retained research artifact verification'


@lru_cache(maxsize=8)
def job_log(job_id):
    # GitHub's own runner decorates command lines with ANSI codes. Consume
    # the bytes in a pipe only; no part of this log is printed or executed.
    endpoint = f'repos/{REPO}/actions/jobs/{int(job_id)}/logs'
    try:
        body = subprocess.check_output(['gh','api','--allow-escape-sequences',endpoint],
                                       stderr=subprocess.PIPE, timeout=30)
    except subprocess.CalledProcessError as exc:
        if b'unknown flag: --allow-escape-sequences' not in (exc.stderr or b''):
            raise
        # Older CLI releases predate this switch and already accept raw logs.
        body = subprocess.check_output(['gh','api',endpoint], stderr=subprocess.PIPE, timeout=30)
    proof = re.compile(rb'^\S+ (?:G11_RESEARCH_HANDOVER_REMOTE_READBACK=PASS|'
                       rb'G11_RESEARCH_HANDOVER_CIPHER_SHA256=[0-9a-f]{64}|'
                       rb'Artifact g11-isolated-research-handover-v1-[0-9-]+ has been successfully uploaded! '
                       rb'Final size is [0-9]+ bytes\. Artifact ID is [0-9]+)$')
    return b'\n'.join(line for line in body.splitlines() if proof.fullmatch(line))


def uploaded_in_log(row, log):
    pattern = (rb'(?m)^\S+ Artifact ' + re.escape(row['name'].encode()) +
               rb' has been successfully uploaded! Final size is [0-9]+ bytes\. Artifact ID is ' +
               str(row['id']).encode() + rb'\r?$')
    return len(re.findall(pattern, log)) == 1


def verified_producer(row):
    job = producer_job(row)
    if any(step['name'] == READBACK_MARKER for step in job.get('steps', ())):
        return passed(job, READBACK_MARKER)
    # The original optional verify step's REST conclusion is success even if
    # it failed. Accept a legacy copy only with both exact upload and proof.
    if not passed(job, 'Verify retained research artifact bytes'):
        return False
    log = job_log(job['id'])
    return uploaded_in_log(row, log) and len(re.findall(
        rb'(?m)^\S+ G11_RESEARCH_HANDOVER_REMOTE_READBACK=PASS\r?$',log)) == 1


def published(row):
    return passed(producer_job(row), 'Publish only the separate research display')


def orphan_cipher_sha(row):
    job = producer_job(row)
    if not (passed(job, 'Persist and read back only the isolated research namespace')
            and passed(job, 'Retain verified research independently of the cache')):
        return ''
    log = job_log(job['id'])
    if not uploaded_in_log(row, log):
        return ''
    matches = re.findall(rb'(?m)^\S+ G11_RESEARCH_HANDOVER_CIPHER_SHA256=([0-9a-f]{64})\r?$',log)
    return matches[0].decode() if len(matches) == 1 else ''


def restore(day, destination, cache_key, cache_file, *, night=False):
    require(date.fromisoformat(day).isoformat() == day, 'RESEARCH_HANDOVER_DAY')
    enabled = day >= '2026-12-03'
    cache_version = (0, 0)
    if cache_key:
        match = re.fullmatch(re.escape(worker.CACHE_PREFIX + day) + r'-(\d+)-(\d+)', cache_key)
        require(match and cache_file.is_file(), 'RESEARCH_HANDOVER_CACHE')
        cache_version = (int(match[1]), int(match[2]))
    try:
        rows = listing(day) if enabled else []
        rows = newest_first(rows)
        verified = [row for row in rows if verified_producer(row)]
    except (subprocess.SubprocessError, OSError):
        if not cache_key:
            raise
        # A transient artifact API failure cannot invalidate an exact native cache.
        rows, verified, enabled = [], [], False
        print('G11_RESEARCH_HANDOVER_ARCHIVE=UNAVAILABLE_USING_CACHE', flush=True)
    eligible = verified[0] if verified else None
    # An interrupted upload is not a deletion candidate. Its exact native cache
    # remains usable. Do not replace a known newer committed state with older data.
    expected = os.environ.get('EXPECTED_RESEARCH_KEY') or ''
    known = re.fullmatch(re.escape(worker.CACHE_PREFIX + day) + r'-(\d+)-(\d+)', expected)
    require(not expected or known, 'RESEARCH_HANDOVER_EXPECTED_KEY')
    if rows and rows[0] not in verified and generation(rows[0]) > cache_version:
        # The original native checkpoint was verified before upload. Re-open its
        # exact encrypted bytes only with its original trusted job's checksum.
        orphan = rows[0]
        expected_sha = orphan_cipher_sha(orphan)
        if expected_sha:
            eligible = orphan
        else:
            require(eligible is not None and not published(orphan), 'RESEARCH_NEWER_INPUT_UNPROVED')
    else:
        expected_sha = ''
    require(not known or max(cache_version, generation(eligible) if eligible else (0, 0)) >= (int(known[1]), int(known[2])),
            'RESEARCH_SELECTED_CACHE_LOST')
    with tempfile.TemporaryDirectory() as temp:
        use_artifact = bool(eligible) and generation(eligible) > cache_version
        if use_artifact:
            key = download(eligible, Path(temp)/'saved')
            require(not expected_sha or isolation.digest(key) == expected_sha, 'RESEARCH_ORPHAN_CIPHER')
            worker.decode(key, destination)
            isolation.read_bundle(destination, day)
        elif cache_key:
            worker.decode(cache_file, destination)
            isolation.read_bundle(destination, day)
        if not night:
            rotate = len(verified) >= 3
            upload = enabled and len(rows) < MAX_COPIES and not rotate
            worker.outputs(previous=verified[0]['id'] if verified else '', count=str(len(rows)), enabled=upload,
                           recover_current=verified[0]['id'] if rotate else '',
                           recover_previous=verified[1]['id'] if rotate else '')
            if enabled and not upload:
                print('G11_RESEARCH_HANDOVER_ARCHIVE=STORAGE_BOUND_CACHE_PRESERVED', flush=True)
    print('G11_RESEARCH_HANDOVER_INPUT=' + ('VERIFIED_ARTIFACT' if use_artifact else
          'VERIFIED_CACHE' if cache_key else 'NO_RETAINED_INPUT'), flush=True)


def verify(day, new_id, source):
    require(0 < source.stat().st_size <= LIMIT, 'RESEARCH_HANDOVER_CIPHER_SIZE')
    rows = listing(day)
    selected = [row for row in rows if row['id'] == new_id]
    run = int(os.environ['GITHUB_RUN_ID'])
    require(len(rows) <= MAX_COPIES and len(selected) == 1 and selected[0]['workflow_run']['id'] == run
            and max(row['workflow_run']['id'] for row in rows) == run
            and selected[0]['latest_attempt'] == int(os.environ['GITHUB_RUN_ATTEMPT']), 'RESEARCH_HANDOVER_UPLOAD_ID')
    with tempfile.TemporaryDirectory() as temp:
        saved = download(selected[0], Path(temp)/'saved')
        require(isolation.digest(saved) == isolation.digest(source), 'RESEARCH_HANDOVER_READBACK')
    worker.outputs(verified=new_id)
    print('G11_RESEARCH_HANDOVER_REMOTE_READBACK=PASS', flush=True)


def prune(day, verified, previous):
    rows = listing(day)
    proven = newest_first(r for r in rows if verified_producer(r))
    require(verified > 0 and previous > 0 and verified != previous and 2 <= len(rows) <= MAX_COPIES
            and [r['id'] for r in proven[:2]] == [verified, previous]
            and max(row['workflow_run']['id'] for row in rows) <= int(os.environ['GITHUB_RUN_ID']),
            'RESEARCH_HANDOVER_RETAIN_TWO')
    for row in proven[2:]:
        subprocess.run(['gh', 'api', '-X', 'DELETE', f'repos/{REPO}/actions/artifacts/{row["id"]}'],
                       check=True, timeout=30)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=('restore','verify','prune'))
    p.add_argument('--day', required=True)
    p.add_argument('--night', action='store_true')
    p.add_argument('--destination', type=Path)
    p.add_argument('--verified', type=int)
    p.add_argument('--previous', type=int)
    p.add_argument('--cipher', type=Path, default=Path('.relay-cache/state.tgz.gpg'))
    args = p.parse_args()
    if args.command == 'restore':
        restore(args.day, args.destination, os.environ.get('MATCHED_RESEARCH_KEY',''), args.cipher, night=args.night)
    elif args.command == 'verify':
        verify(args.day, args.verified,args.cipher)
    else:
        prune(args.day,args.verified,args.previous)
