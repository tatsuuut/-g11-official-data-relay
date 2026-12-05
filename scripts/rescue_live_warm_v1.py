"""Reuse one typed LIVE worker only after its first durable public receipt.

The two capture passes share the original eight-source budget. This adapter
does not implement a predictor or change any input, plan, cutoff or model.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

import encrypt_runtime_state_v1 as checkpoint
import missing_morning_rescue_v1 as missing
from predeadline_content_retry_v1 import charged_sources

SCHEMA = 'G11_TYPED_LIVE_BOUNDED_WARM_CONTEXT_V1'
CONTEXT = 'rescue-warm-context.json'


def require(ok, code):
    if not ok:
        raise ValueError('RESCUE_WARM_' + code)


def read(path):
    return json.loads(Path(path).read_bytes())


def digest(value):
    return missing.sha(checkpoint.canonical(value))


def remaining_budget(first):
    acquisition = first.get('ACQUISITION', {})
    remaining = acquisition.get('WARM_REMAINING')
    if remaining is None:
        return 0
    charged = charged_sources(acquisition)
    require(type(remaining) is int and 1 <= remaining <= 7 and charged
            and len(charged) + remaining == 8, 'TOTAL_SOURCE_BUDGET')
    return remaining


def select(day, *, state=Path('.relay-state'), out=Path('.relay-output')):
    import rescue_compact_checkpoint_v1 as compact
    compact._scope(day, live=True)
    run = os.environ['GITHUB_RUN_ID']
    state, out = Path(state), Path(out)
    cipher, _, proof_path = compact.paths('post', out)
    proof = compact._signed_read(proof_path)
    require(proof.get('schema') == compact.PROOF_SCHEMA and proof.get('day') == day
            and proof.get('run_id') == run and proof.get('stage') == 'post'
            and proof.get('capture_stage', 'critical') == 'critical'
            and proof.get('delta_key') == f'g11-state-v4-rescue-delta-{day}-{run}-post'
            and proof.get('delta_cipher_sha256') == checkpoint.file_sha(cipher), 'FIRST_RECEIPT_PROOF')
    first = read(state / 'rescue/predeadline-audit.json')
    require(first == read(out / 'result.json') and first.get('OPERATIONAL_DATE_JST') == day
            and first.get('STATUS') == 'SAME_DAY_RESCUE_COMPLETE'
            and first.get('PHASE') == 'PREDEADLINE_RESCUE'
            and first.get('CAPTURE_STAGE') == 'critical' and first.get('CAPTURE_BUDGET') == 8,
            'FIRST_RESULT')
    remaining = remaining_budget(first)
    if not remaining:
        return compact._outputs({'enabled': False})
    manifest = compact._archive_manifest(day, proof['delta_key'], cipher)
    require(compact.digest(manifest) == proof['manifest_sha256']
            and compact.digest(manifest['target']) == proof['target_sha256']
            and manifest['target']['inventory']['files']['rescue/predeadline-audit.json']['sha256']
                == checkpoint.file_sha(state / 'rescue/predeadline-audit.json'), 'FIRST_RESULT_DURABLE')
    cert = missing.verify_boundary(state / 'rescue', day)
    context = {'schema': SCHEMA, 'day': day, 'run_id': run,
        'authority_sha256': cert['authority_sha256'], 'remaining': remaining,
        'first_acquisition': first['ACQUISITION'],
        'first_audit_sha256': checkpoint.file_sha(state / 'rescue/predeadline-audit.json'),
        'post_proof_sha256': checkpoint.file_sha(proof_path),
        'post_cipher_sha256': checkpoint.file_sha(cipher)}
    context['context_sha256'] = digest(context)
    path = out / CONTEXT
    require(not path.exists(), 'SECOND_WARM_PASS_FORBIDDEN')
    checkpoint.atomic_json(path, context)
    return compact._outputs({'enabled': True, 'remaining': remaining})


def request_budget(state, day, run, cert, out):
    """Native entry reads only a context bound to this run's verified first pass."""
    stage = os.environ.get('G11_RESCUE_CAPTURE_STAGE', 'critical')
    require(stage in {'critical', 'warm'}, 'CAPTURE_STAGE')
    if stage == 'critical':
        require(not os.environ.get('G11_WARM_CAPTURE_REMAINING'), 'UNBOUND_REMAINING_BUDGET')
        return 8
    context = read(Path(out) / CONTEXT)
    missing.signed(context, 'context_sha256')
    require(context.get('schema') == SCHEMA and context.get('day') == day == '2026-12-05'
            and context.get('run_id') == str(run) == os.environ.get('GITHUB_RUN_ID')
            and context.get('authority_sha256') == cert['authority_sha256']
            and os.environ.get('G11_WARM_FIRST_PUBLIC_READBACK') == str(run)
            and os.environ.get('G11_WARM_CAPTURE_REMAINING') == str(context.get('remaining'))
            and context.get('post_proof_sha256') == checkpoint.file_sha(Path(out) / 'rescue-post-proof.json')
            and context.get('post_cipher_sha256') == checkpoint.file_sha(Path(out) / 'rescue-post-delta.tgz.gpg'),
            'CURRENT_VERIFIED_FIRST_PASS')
    first = {'ACQUISITION': context['first_acquisition']}
    require(remaining_budget(first) == context['remaining'], 'REMAINING_BUDGET')
    require(checkpoint.file_sha(Path(state) / 'rescue/predeadline-audit.json') == context['first_audit_sha256'],
            'FIRST_AUDIT_CHANGED')
    return context['remaining']


def run(day, *, state=Path('.relay-state'), out=Path('.relay-output'), source=Path('.g11-private')):
    import rescue_compact_checkpoint_v1 as compact
    compact._scope(day, live=True)
    state, out, source = (Path(path).resolve() for path in (state, out, source))
    context = read(out / CONTEXT)
    cert = missing.verify_boundary(state / 'rescue', day, source_root=source)
    env = dict(os.environ, G11_PRIVATE_REPO_TOKEN='', G11_RESCUE_CAPTURE_STAGE='warm',
        G11_WARM_FIRST_PUBLIC_READBACK=os.environ['GITHUB_RUN_ID'],
        G11_WARM_CAPTURE_REMAINING=str(context['remaining']), G11_URGENT_WARM_HANDOFF='true')
    original = dict(os.environ)
    try:
        os.environ.update({key: env[key] for key in ('G11_RESCUE_CAPTURE_STAGE',
            'G11_WARM_FIRST_PUBLIC_READBACK', 'G11_WARM_CAPTURE_REMAINING')})
        budget = request_budget(state, day, os.environ['GITHUB_RUN_ID'], cert, out)
    finally:
        for key in ('G11_RESCUE_CAPTURE_STAGE', 'G11_WARM_FIRST_PUBLIC_READBACK', 'G11_WARM_CAPTURE_REMAINING'):
            if key in original:
                os.environ[key] = original[key]
            else:
                os.environ.pop(key, None)
    began = missing.clock()
    claim = {'schema': SCHEMA, 'day': day, 'run_id': os.environ['GITHUB_RUN_ID'],
        'context_sha256': context['context_sha256'], 'started_at_jst': began.isoformat()}
    # A failed partial acquisition cannot spend these same slots a second time.
    with (out / 'rescue-warm-started.json').open('xb') as handle:
        handle.write(checkpoint.canonical(claim) + b'\n')
        handle.flush()
        os.fsync(handle.fileno())
    command = [sys.executable, str(Path(__file__).resolve().with_name('daily_predeadline_authority_recovery_v1.py')),
        'predeadline', '--phase', 'predeadline', '--operational-date', day,
        '--state-root', str(state), '--feed-output', str(out / 'feed.json'),
        '--public-run-id', os.environ['GITHUB_RUN_ID'], '--app-origin', missing.SITE]
    subprocess.run(command, cwd=source, env=env, check=True, timeout=240)
    result = read(state / 'rescue/predeadline-audit.json')
    require(result.get('STATUS') == 'SAME_DAY_RESCUE_COMPLETE'
            and result.get('OPERATIONAL_DATE_JST') == day and result.get('CAPTURE_STAGE') == 'warm'
            and result.get('CAPTURE_BUDGET') == budget
            and began <= datetime.fromisoformat(result['STARTED_AT_JST']) <= missing.clock(), 'ACTUAL_WARM_RESULT')
    first, second = charged_sources(context['first_acquisition']), charged_sources(result['ACQUISITION'])
    require(not first.intersection(second) and len(second) <= budget and len(first) + len(second) <= 8,
            'TOTAL_SOURCE_BUDGET')
    checkpoint.atomic_json(out / 'result.json', result)
    print('G11_TYPED_WARM_CAPTURE=PASS FIRST_CHARGED=' + str(len(first))
          + ' WARM_CHARGED=' + str(len(second)) + ' TOTAL_BUDGET=8', flush=True)


def salvage(day, *, state=Path('.relay-state'), out=Path('.relay-output'),
            cipher=Path('.relay-cache/state.tgz.gpg')):
    """Admit a complete failure checkpoint without publishing its partial work."""
    import rescue_compact_checkpoint_v1 as compact
    compact._scope(day, live=True)
    state, out = Path(state), Path(out)
    cert = compact._certificate(state, day, source=True)
    baseline = compact._baseline(state, cert)
    working = compact._signed_read(out / 'rescue-working-index.json')
    require(working.get('schema') == compact.BASE_SCHEMA and working.get('day') == day,
            'SALVAGE_WORKING_INDEX')
    current = compact._inventory(state, working)
    compact._transition(working, current, cert)
    base = compact._base(day, working['base_key'], cipher=cipher, out=out)
    receipts = compact._live_receipts(state, baseline, full_base=base)
    require(all(receipts.get(key) == value for key, value in working.get('live_receipts', {}).items()),
            'SALVAGE_PRIOR_RECEIPT_CHANGED')
    # A failure after a real GET retains its response, ledger and provider hold
    # in the ordinary complete checkpoint. No candidate/result is promoted.
    print('G11_TYPED_WARM_FAILURE_STATE=VERIFIED_FOR_COMPLETE_PERSISTENCE', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('select', 'run', 'salvage'))
    parser.add_argument('--day', required=True)
    args = parser.parse_args()
    return {'select': select, 'run': run, 'salvage': salvage}[args.mode](args.day)


if __name__ == '__main__':
    main()
