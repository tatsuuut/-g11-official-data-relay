"""One bounded retry for rejected official inputs; frozen admission stays intact.

Never hold newly acquired input behind a retry. Only an otherwise empty capture
may revisit at most two content-rejected sources after their existing pause.
The reviewed canonical collector still owns HTTP pacing, request budgets,
parsing, eligibility, immutable saves and cutoff checks. No model is called here.
"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache, wraps
import hashlib
import inspect
import json
import os
import re
import textwrap
import types

COLLECTOR_SHA = '6eef8e082ae3d6c874d83844bbb2fcae04fd0ceab3d829db5a511d29da6a9017'
ALTERNATE_COLLECTOR_SHA = '30327ede38a6cab3fcd7e031e82045c7f7b7a70f86687412c6a9b7087e5ad05b'
# Keep the frozen, withdrawal-aware and verified shared-input reuse collectors.
COLLECTOR_SHAS = frozenset({
    COLLECTOR_SHA,
    'a40b3bdfb83e88fac0b12485add0536a1a60555ac32b15ba1af1687ddb2f8649',
    ALTERNATE_COLLECTOR_SHA,
})
MAX_WAIT_SECONDS = 30
MIN_REMAINING_SECONDS = 180
RETRY_START_WINDOW_SECONDS = 60
MAX_RETRY_SOURCES = 2
MAX_HOST_RESUME_WAIT_SECONDS = 180
PACED_CAPTURE_FROM = date(2026, 11, 19)
HEALTHY_SPACING_SECONDS = 15
DEGRADED_SPACING_SECONDS = 30
# Budget the first verified checkpoint/readback and native finalization before
# leaving a later race to the same worker's remaining serial capture slots.
URGENT_READY_SECONDS = 180
# Once the five-minute server-readback target is already under pressure,
# publish a complete pair before spending serial slots on a later deadline.
FIRST_PAIR_READBACK_TARGET_FROM = date(2026, 12, 3)
FIRST_PAIR_READBACK_TARGET_SECONDS = 5 * 60
HANDOFF_SETUP_SECONDS = 145
# A warm pass has no third publication slot. Yield only when the existing
# continuation has room for this checkpoint/readback and its own preparation.
# These are scheduling reserves, not a bound on GitHub queue latency. The
# canonical collector still rechecks every cutoff after restore and pacing.
WARM_HANDOFF_FROM = date(2026, 11, 22)
WARM_PUBLICATION_RESERVE_SECONDS = 145
WARM_SUCCESSOR_SETUP_SECONDS = 145
MAX_WARM_DUE_WAIT_SECONDS = 60


def _warm_pending(runner, now, latest_due, *, satisfied=()):
    """Inspect the existing verified plan, without creating or advancing tasks."""
    from predeadline_capture_window_v1 import effective_due
    from predeadline_input_health_v1 import verified_cancelled_venue_days
    if (now.utcoffset() != timedelta(hours=9) or latest_due.date() != now.date()
            or official_host_guard(runner.store, now)):
        return []
    morning = runner.store.load_verified_snapshot('morning', 'official-day-input')
    plan = morning['SNAPSHOT']['PAYLOAD']['PREDEADLINE_PLAN']
    _, eligible, _ = runner._formal_prediction_scope(morning, failure_prefix='DUE_PREDEADLINE_GATE')
    cancelled = verified_cancelled_venue_days(runner.store, plan, now)
    seen, pending = set(), []
    for task in plan:
        sid, key, kind = task['SOURCE_ID'], task['RACE_KEY'], task['KIND']
        due = datetime.fromisoformat(task['DUE_AT_JST'])
        end = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        if (kind not in {'BEFOREINFO', 'ODDS3T'} or sid != kind.lower() + '-' + key
                or sid in seen or key[:8] != now.strftime('%Y%m%d')
                or any(at.utcoffset() != timedelta(hours=9) or at.date() != now.date()
                       for at in (due, end)) or end - due != timedelta(minutes=7)):
            raise ValueError('WARM_SOURCE_BINDING')
        seen.add(sid)
        if (sid in satisfied or key not in eligible or key[:-3] in cancelled or now >= end
                or (runner.store.root / 'snapshots' / 'predeadline' / (sid + '.json')).exists()):
            continue
        due = effective_due(due, end)
        if due <= latest_due:
            pending.append((due, end, sid))
    return pending


def _clean_capture(result, *, terminal=()):
    return (not any(result.get(name) for name in
                    ('DEFERRED', 'REJECTED', 'TASK_DEFERRED', 'RETRYABLE_FAILURES'))
            and all(row.get('SOURCE_ID') in terminal for row in result.get('UNAVAILABLE', ())))


def _warm_terminal_unavailable(result, runner, now):
    """Do not let closed, plan-bound tasks hold unrelated eligible races."""
    if not result.get('UNAVAILABLE'):
        return set()
    morning = runner.store.load_verified_snapshot('morning', 'official-day-input')
    plan = morning['SNAPSHOT']['PAYLOAD']['PREDEADLINE_PLAN']
    by_source = {task['SOURCE_ID']: task for task in plan}
    if len(by_source) != len(plan):
        raise ValueError('WARM_SOURCE_BINDING')
    terminal = set()
    for row in result['UNAVAILABLE']:
        sid, key = row.get('SOURCE_ID'), row.get('RACE_KEY')
        task = by_source.get(sid)
        if (task is None or key != task['RACE_KEY']
                or task['KIND'] not in {'BEFOREINFO', 'ODDS3T'}
                or sid != task['KIND'].lower() + '-' + key
                or not re.fullmatch(now.strftime('%Y%m%d')
                    + r'-(?:0[1-9]|1[0-9]|2[0-4])-(?:0[1-9]|1[0-2])', key)):
            continue
        due = datetime.fromisoformat(task['DUE_AT_JST'])
        end = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        if (now.utcoffset() != timedelta(hours=9)
                or any(at.utcoffset() != timedelta(hours=9) or at.date() != now.date()
                       for at in (due, end)) or end - due != timedelta(minutes=7)):
            raise ValueError('WARM_SOURCE_BINDING')
        verified_withdrawal = (row.get('REASON') == 'OFFICIAL_WITHDRAWAL_UNSUPPORTED_FIELD_SIZE'
            and isinstance(row.get('AVAILABILITY_SNAPSHOT_SHA256'), str)
            and re.fullmatch('[a-f0-9]{64}', row['AVAILABILITY_SNAPSHOT_SHA256']))
        # The native collector rechecks withdrawal receipts and raw input before
        # returning its evidence SHA. Unknown live failures remain blocking.
        if now >= end or verified_withdrawal:
            terminal.add(sid)
    return terminal


def _verified_alternates(result):
    # Trust only the native collector's completed alternate readback. Mere
    # alternate-file existence never suppresses primary acquisition here.
    return {row['SOURCE_ID'] for row in result['SKIPPED']
            if row.get('REASON') == 'VERIFIED_ALTERNATE_ALREADY_SAVED'}


def charged_sources(result, reason='WARM_CAPTURE_SLOT_BINDING'):
    """Count captured sources, including successful reads discarded at the cutoff."""
    acquired, late = result['ACQUIRED'], result.get('LATE_CAPTURED', [])
    if (not isinstance(acquired, list) or not isinstance(late, list)
            or not all(isinstance(sid, str) for sid in acquired + late)
            or len(set(acquired + late)) != len(acquired) + len(late)
            or any(sid not in result.get('MISSED', ()) for sid in late)):
        raise ValueError(reason)
    return set(acquired + late)


def arm_normal_warm(first, runner, max_requests, *, early_capture):
    """Publish this partial capture first, then reuse only its unspent slots."""
    now = runner.client.clock()
    if (not early_capture or os.environ.get('G11_URGENT_WARM_HANDOFF') != 'true'
            or os.environ.get('G11_WARM_CAPTURE_REMAINING') or now.date() < WARM_HANDOFF_FROM
            or max_requests != 8 or not first['ACQUIRED'] or len(charged_sources(first)) >= max_requests
            or 'WARM_REMAINING' in first):
        return first
    try:
        terminal = _warm_terminal_unavailable(first, runner, now)
        if not _clean_capture(first, terminal=terminal):
            return first
        # No wait before the first LOCK/publication. A task becoming due during
        # that existing delivery can use this worker instead of another restore.
        pending = _warm_pending(runner, now, now + timedelta(
            seconds=WARM_PUBLICATION_RESERVE_SECONDS + MAX_WARM_DUE_WAIT_SECONDS),
            satisfied=_verified_alternates(first) | terminal)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        _report('NORMAL_WARM_SELECTION_SKIPPED', error_type=type(exc).__name__)
        return first
    if not pending:
        return first
    first['WARM_REMAINING'] = max_requests - len(charged_sources(first))
    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a') as handle:
            handle.write('warm=true\n')
    _report('NORMAL_PARTIAL_PUBLICATION_HANDOFF', acquired=len(first['ACQUIRED']),
            remaining_request_slots=first['WARM_REMAINING'],
            next_due_at_jst=min(pending)[0].isoformat())
    return first


def resume_at_warm_due(first, runner, capture, max_requests):
    """Wait once only after the same run's first verified public readback."""
    run_id = os.environ.get('GITHUB_RUN_ID')
    if (not run_id or os.environ.get('G11_WARM_FIRST_PUBLIC_READBACK') != run_id
            or os.environ.get('G11_WARM_CAPTURE_REMAINING') != str(max_requests)
            or first['ACQUIRED'] or len(charged_sources(first)) >= max_requests):
        return first
    now = runner.client.clock()
    try:
        terminal = _warm_terminal_unavailable(first, runner, now)
        if not _clean_capture(first, terminal=terminal):
            return first
        satisfied = _verified_alternates(first) | terminal
        pending = _warm_pending(runner, now, now + timedelta(seconds=MAX_WARM_DUE_WAIT_SECONDS),
                                satisfied=satisfied)
        future = [row for row in pending if now < row[0]]
        if not future or any(row[0] <= now for row in pending):
            return first
        due = min(future)[0]
        _report('WAIT_FOR_WARM_DUE', due_at_jst=due.isoformat(), wait_seconds=(due-now).total_seconds())
        runner.sleeper((due-now).total_seconds())
        wake = runner.client.clock()
        if (wake < due or wake.date() != now.date()
                or not _warm_pending(runner, wake, wake, satisfied=satisfied)):
            _report('WARM_DUE_WAKEUP_SKIPPED')
            return first
    except (OSError, KeyError, TypeError, ValueError) as exc:
        _report('WARM_DUE_SELECTION_SKIPPED', error_type=type(exc).__name__)
        return first
    second = capture(runner, max_requests=max_requests - len(charged_sources(first)), early_wait_seconds=0)
    result = merge_attempts(first, second)
    if 'WARM_REMAINING' in second:
        result['WARM_REMAINING'] = second['WARM_REMAINING']
    return result


def urgent_pair_handoff(store, task, deadline, now, following, eligible, cancelled_days,
                        remaining_slots, *, acquired=(), plan=()):
    """Return to normal LOCK, persistence and public delivery before later GETs."""
    if (os.environ.get('G11_URGENT_WARM_HANDOFF') != 'true'
            or now.date() < date(2026, 11, 20) or remaining_slots <= 0):
        return False
    key = task['RACE_KEY']
    pre = store.root / 'snapshots' / 'predeadline'
    warm = bool(os.environ.get('G11_WARM_CAPTURE_REMAINING')) and now.date() >= WARM_HANDOFF_FROM
    if not warm and not all((pre / f'{kind}-{key}.json').is_file() for kind in ('beforeinfo', 'odds3t')):
        return False  # Finish this pair in the first pass before yielding.
    if warm or now.date() >= FIRST_PAIR_READBACK_TARGET_FROM:
        # A later pair must not hide a previously completed, earlier deadline.
        # Only this pass's acquired races count; restored LOCKs are not recut.
        changed = {row['RACE_KEY'] for row in plan if row['SOURCE_ID'] in acquired}
        ready = [(datetime.fromisoformat(row['MUST_FINISH_BEFORE_JST']), row['RACE_KEY'])
                 for row in plan if row['RACE_KEY'] in changed
                 and row['RACE_KEY'] in eligible and row['RACE_KEY'][:-3] not in cancelled_days
                 and all((pre / f'{kind}-{row["RACE_KEY"]}.json').is_file()
                         for kind in ('beforeinfo', 'odds3t'))]
        ready = [(end, race) for end, race in ready if now < end]
        if not ready:
            return False
        deadline, key = min(ready)
    if warm:
        ready_seconds = WARM_PUBLICATION_RESERVE_SECONDS + remaining_slots * DEGRADED_SPACING_SECONDS
    else:
        ready_seconds = (FIRST_PAIR_READBACK_TARGET_SECONDS
                         if now.date() >= FIRST_PAIR_READBACK_TARGET_FROM else URGENT_READY_SECONDS)
    if not 0 < (deadline - now).total_seconds() <= ready_seconds:
        return False
    from predeadline_capture_window_v1 import effective_due
    pending = []
    for row in following:
        if (row['RACE_KEY'] not in eligible or row['RACE_KEY'][:-3] in cancelled_days
                or (pre / (row['SOURCE_ID'] + '.json')).is_file()):
            continue
        end = datetime.fromisoformat(row['MUST_FINISH_BEFORE_JST'])
        due = effective_due(datetime.fromisoformat(row['DUE_AT_JST']), end)
        if due <= now < end:
            pending.append(end)
    if not pending:
        return False
    # In the expanded window leave each already-due follow-on task a
    # five-minute margin after handoff setup and its turn in the paced queue.
    # Close or tied races that cannot afford that delay stay in this capture.
    if not warm and (deadline - now).total_seconds() > URGENT_READY_SECONDS:
        for slot, end in enumerate(sorted(pending)[:remaining_slots], start=1):
            reserve = HANDOFF_SETUP_SECONDS + slot * DEGRADED_SPACING_SECONDS
            if (end - now).total_seconds() < reserve + FIRST_PAIR_READBACK_TARGET_SECONDS:
                return False
    # An overlapping race with too little time for continuation capture stays
    # here. Include the warm publication and fresh worker setup, including ties.
    setup = (WARM_PUBLICATION_RESERVE_SECONDS + WARM_SUCCESSOR_SETUP_SECONDS
             if warm else HANDOFF_SETUP_SECONDS)
    successor_budget = setup + remaining_slots * DEGRADED_SPACING_SECONDS
    if (min(pending) - now).total_seconds() < successor_budget:
        return False
    _report('WARM_PAIR_PUBLICATION_HANDOFF' if warm else 'URGENT_PAIR_PUBLICATION_HANDOFF', race_key=key,
            remaining_seconds=round((deadline - now).total_seconds(), 3),
            following_due_sources=len(pending), next_deadline_jst=min(pending).isoformat(),
            **({'remaining_request_slots': remaining_slots,
                'publication_reserve_seconds': WARM_PUBLICATION_RESERVE_SECONDS,
                'successor_capture_reserve_seconds': successor_budget} if warm else {}))
    if not warm and (output := os.environ.get('GITHUB_OUTPUT')):
        with open(output, 'a') as handle:
            handle.write('warm=true\n')
    return True


def resume_warm():
    """Use only the unspent slots of the verified, publicly delivered first pass."""
    from pathlib import Path
    import shutil
    import subprocess
    import sys
    root = Path(os.environ['GITHUB_WORKSPACE'])
    out = root / '.relay-output'
    first = json.loads((out / 'result.json').read_bytes())
    gate, source = first['CRITICAL'], first['ACQUISITION']
    slots = source['WARM_REMAINING']
    run_id = os.environ['GITHUB_RUN_ID']
    day = first['OPERATIONAL_DATE_JST']
    if (gate.get('CRITICAL_CHECKPOINT_STATUS') != 'PASS' or gate.get('LAST_CRITICAL_RUN_ID') != run_id
            or gate.get('OPERATIONAL_DATE') != day or type(slots) is not int or not 1 <= slots <= 7
            or not source['ACQUIRED'] or slots + len(charged_sources(source, 'WARM_FIRST_RECEIPT_OR_BUDGET')) != 8
            or not (out / 'hot-delta-readback.json').stat().st_size):
        raise ValueError('WARM_FIRST_RECEIPT_OR_BUDGET')
    readback = (out / 'hot-delta-readback.json').read_bytes()
    public = json.loads(readback)
    binding = public.get('daily_runtime', {})
    runtime_sha = gate.get('RUNTIME_SOURCE_SHA')
    if (public.get('operational_date_jst') != day or public.get('stage') != 'PREDEADLINE'
            or public.get('status') != 'PASS' or str(public.get('source', {}).get('run_id')) != run_id
            or binding.get('schema') != 'G11_DAILY_RUNTIME_AUTHORITY_V1'
            or binding.get('operational_date_jst') != day or binding.get('phase') != 'PREDEADLINE'
            or binding.get('immutable') is not True
            or binding.get('authority_sha256') != gate['AUTHORITY_SHA256']
            or (runtime_sha and (binding.get('runtime_source_sha') != runtime_sha
                                or public.get('source', {}).get('github_sha') != runtime_sha))):
        raise ValueError('WARM_FIRST_PUBLIC_READBACK')
    accepted = (out / 'hot-delta-accepted').read_text().strip()
    if not re.fullmatch('[0-9a-f]{64}', accepted):
        raise ValueError('WARM_FIRST_PUBLIC_READBACK')
    receipt = json.loads((root / '.relay-state' / 'daily-runtime' / day / 'delivery'
                          / 'PREDEADLINE' / (accepted + '.json')).read_bytes())
    if (receipt.get('schema') != 'G11_DAILY_SITE_DELIVERY_RECEIPT_V1'
            or receipt.get('operational_date_jst') != day or receipt.get('phase') != 'PREDEADLINE'
            or receipt.get('authority_sha256') != gate['AUTHORITY_SHA256']
            or (runtime_sha and receipt.get('runtime_source_sha') != runtime_sha)
            or receipt.get('site_payload_sha256') != accepted
            or receipt.get('site_get_sha256') != hashlib.sha256(readback).hexdigest()
            or receipt.get('http_success') is not True or receipt.get('site_get_readback') != 'PASS'):
        raise ValueError('WARM_FIRST_PUBLIC_READBACK')
    shutil.copyfile(out / 'result.json', out / 'first-critical-result.json')
    warm = out / 'warm-result.json'
    handoff_enabled = (date.fromisoformat(day) >= WARM_HANDOFF_FROM
                       and os.environ.get('G11_WARM_CONTINUATION_READY') == 'true')
    subprocess.run([sys.executable, '-S', str(root / 'scripts/daily_predeadline_authority_recovery_v1.py'),
        'critical', '--state-root', str(root / '.relay-state'), '--operational-date', day,
        '--run-id', run_id, '--result', str(warm)], cwd=root / '.g11-private', check=True,
        env={**os.environ, 'G11_WARM_CAPTURE_REMAINING': str(slots),
             'G11_WARM_FIRST_PUBLIC_READBACK': run_id,
             'G11_URGENT_WARM_HANDOFF': str(handoff_enabled).lower(),
             'G11_PRIVATE_REPO_TOKEN': ''})
    second = json.loads(warm.read_bytes())
    after = second['CRITICAL']
    acquired = second['ACQUISITION']['ACQUIRED']
    charged = charged_sources(second['ACQUISITION'], 'WARM_CHECKPOINT_OR_BUDGET')
    remaining = second['ACQUISITION'].get('WARM_REMAINING', 0)
    if (after.get('CRITICAL_CHECKPOINT_STATUS') != 'PASS' or after.get('LAST_CRITICAL_RUN_ID') != run_id
            or after.get('OPERATIONAL_DATE') != day or after.get('AUTHORITY_SHA256') != gate['AUTHORITY_SHA256']
            or len(charged) > slots or charged.intersection(charged_sources(source))
            or type(remaining) is not int or remaining < 0
            or (remaining and (not handoff_enabled
                or not 0 < remaining < slots or remaining + len(charged) != slots))):
        raise ValueError('WARM_CHECKPOINT_OR_BUDGET')
    warm.replace(out / 'result.json')
    if remaining:
        _report('WARM_REMAINDER_TO_EXISTING_CONTINUATION', remaining_request_slots=remaining,
                acquired=len(acquired), additional_publications=0)


def _report(status, **fields):
    print('G11_PREDEADLINE_CONTENT_RETRY=' + json.dumps(
        {'status': status, **fields}, sort_keys=True), flush=True)


def select_retry(first, plan, now, *, early_capture=False):
    """Select existing, same-day content pauses; do not retry HTTP failures."""
    if now.utcoffset() != timedelta(hours=9):
        raise ValueError('CONTENT_RETRY_TIMEZONE')
    if first['ACQUIRED']:
        return [], 0, 'PUBLICATION_READY'
    if first['DEFERRED'] or first['RETRYABLE_FAILURES'] or first['UNAVAILABLE']:
        return [], 0, 'EXISTING_FAILURE_POLICY'
    pending = first['REJECTED'] + first['TASK_DEFERRED']
    if not pending or len(pending) > MAX_RETRY_SOURCES:
        return [], 0, 'NO_BOUNDED_CONTENT_RETRY'
    by_source = {row['SOURCE_ID']: row for row in plan}
    if len(by_source) != len(plan):
        raise ValueError('CONTENT_RETRY_DUPLICATE_PLAN')
    selected, delays = [], []
    for row in pending:
        if row in first['TASK_DEFERRED'] and row['REASON'] != 'SOURCE_CONTENT_PAUSED':
            return [], 0, 'EXISTING_FAILURE_POLICY'
        sid = row['SOURCE_ID']
        task = by_source[sid]
        due = datetime.fromisoformat(task['DUE_AT_JST'])
        deadline = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        retry_at = datetime.fromisoformat(row['RETRY_AT_JST'])
        if (task['KIND'] not in {'BEFOREINFO', 'ODDS3T'}
                or sid != task['KIND'].lower() + '-' + task['RACE_KEY']
                or row['RACE_KEY'] != task['RACE_KEY']
                or task['RACE_KEY'][:8] != now.strftime('%Y%m%d')
                or any(t.utcoffset() != timedelta(hours=9)
                       or t.date() != now.date() for t in (due, deadline, retry_at))
                or deadline - due != timedelta(minutes=7)
                or sid in selected):
            raise ValueError('CONTENT_RETRY_SOURCE_BINDING')
        if early_capture:
            from predeadline_capture_window_v1 import effective_due
            due = effective_due(due, deadline)
        if due > now:
            raise ValueError('CONTENT_RETRY_SOURCE_BINDING')
        delay = max(0, (retry_at - now).total_seconds())
        if delay > MAX_WAIT_SECONDS or (deadline - now).total_seconds() < MIN_REMAINING_SECONDS:
            return [], 0, 'INSUFFICIENT_TIME'
        selected.append(sid)
        delays.append(delay)
    return selected, max(delays), 'READY'


def official_host_guard(store, now):
    state = store.ledger.state()
    if state['STOPPED'] is True:
        return {'REASON': 'PIPELINE_STOPPED'}
    until = state['PAUSE_UNTIL'].get('www.boatrace.jp')
    if until and now < until:
        return {'REASON': 'HOST_PAUSED', 'RETRY_AT_JST': until.isoformat(timespec='seconds')}
    return None


def content_retry_at(state, source_id):
    invalid = state['CONTENT_INVALID_COUNTS'].get(source_id, 0)
    if invalid:
        # Extend the ledger's own retry time. After a standard 30s pause
        # the total wait becomes 90s on the first rejection and 180s thereafter.
        extra = 60 if invalid == 1 else 150
        return state['SOURCE_PAUSE_UNTIL'][source_id] + timedelta(seconds=extra)
    return None


def capture_pause(store, source_id, now):
    """Delay new GETs using the shared daily ledger, including prior workers."""
    if now.date() < PACED_CAPTURE_FROM or store.response_receipt(source_id) is not None:
        return None
    state = store.ledger.state()
    if (state['STOPPED'] or state['ACTIVE_REQUEST'] is not None
            or (source_id.startswith('odds3t-') and state['ODDS_STOPPED'])):
        return None  # The canonical client owns stop and interrupted-request recovery.
    retry_at = content_retry_at(state, source_id)
    if retry_at is not None and now < retry_at:
        return 'SOURCE_CONTENT_PAUSED', retry_at
    previous = state['LAST_REQUEST_AT']
    if previous is not None:
        spacing = DEGRADED_SPACING_SECONDS if state['DEGRADED'] else HEALTHY_SPACING_SECONDS
        retry_at = previous + timedelta(seconds=spacing)
        if now < retry_at:
            return 'SERIAL_PACING', retry_at
    return None


def _isolate_host(source):
    # Only the reviewed collector hashes get here. Keep validation, source
    # receipt verification, race scope, immutable writes and cutoff in the original.
    # A refused recovery claim makes the same exact due sources unavailable
    # without starting official HTTP. Preserve those per-task reasons after the
    # host pause expires so the existing fallback selector can see them. The
    # selector still owns its T-7 window, provider budget and global STOP gate.
    changes = [
        ('        task_index = 0\n', '        deferred = _host_guard(self.store, self.client.clock())\n'
         '        cancelled_days = _cancelled_days(self.store, plan, self.client.clock())\n        task_index = 0\n'),
        ('            if now >= deadline:\n                missed.append(',
         '            cancellation = cancelled_days.get(task["RACE_KEY"][:-3])\n'
         '            if cancellation and self.store.response_receipt(task["SOURCE_ID"]) is None:\n'
         '                skipped.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"],\n'
         '                                "REASON": "OFFICIAL_VENUE_DAY_CANCELLED", "EVIDENCE_SHA256": cancellation})\n'
         '                task_index += 1\n'
         '                continue\n'
         '            if now >= deadline:\n                missed.append('),
        ('            try:\n                receipt, parsed = ',
         '            if deferred and self.store.response_receipt(task["SOURCE_ID"]) is None:\n'
         '                task_deferred.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"], **deferred})\n'
         '                task_index += 1\n'
         '                continue\n'
         '            pause = _capture_pause(self.store, task["SOURCE_ID"], now) if not deferred else None\n'
         '            if pause is not None:\n'
         '                reason, retry_at = pause\n'
         '                if reason == "SERIAL_PACING" and retry_at < deadline:\n'
         '                    self.sleeper(max(0, (retry_at - self.client.clock()).total_seconds()))\n'
         '                    continue\n'
         '                task_deferred.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"],\n'
         '                                      "REASON": reason, "RETRY_AT_JST": _format_jst(retry_at)})\n'
         '                task_index += 1\n'
         '                continue\n'
         '            if self.client.clock() >= deadline:\n'
         '                missed.append(task["SOURCE_ID"]); task_index += 1\n'
         '                continue\n'
         '            try:\n                receipt, parsed = '),
        ('                delay = max(0.0, (exc.retry_at - now).total_seconds())\n',
         '                if exc.reason == "LIVE_RECOVERY_DEADLINE_TOO_CLOSE":\n'
         '                    task_deferred.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"],\n'
         '                                          "REASON": exc.reason, "RETRY_AT_JST": _format_jst(exc.retry_at)})\n'
         '                    task_index += 1\n'
         '                    continue\n'
         '                if exc.reason in ("HOST_PAUSED", "LIVE_RECOVERY_ADMISSION_REQUIRED",\n'
         '                                   "LIVE_RECOVERY_CLAIM_DEFERRED", "LIVE_RECOVERY_CLAIM_SPENT"):\n'
         '                    deferred = {"REASON": exc.reason, "RETRY_AT_JST": _format_jst(exc.retry_at)}\n'
         '                    task_deferred.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"], **deferred})\n'
         '                    task_index += 1\n'
         '                    continue\n'
         '                delay = max(0.0, (exc.retry_at - now).total_seconds())\n'),
        ('                reason = str(exc)\n',
         '                reason = str(exc)\n'
         '                if reason in ("HTTP_403", "HTTP_429"):\n'
         '                    _observe_refusal(task["SOURCE_ID"], exc, self.store.ledger)\n'
         '                if reason in ("HTTP_403", "HTTP_429", "PIPELINE_STOPPED"):\n'
         '                    deferred = _host_guard(self.store, self.client.clock()) or deferred\n'
         '                if reason == "PIPELINE_STOPPED" and deferred and deferred["REASON"] == reason:\n'
         '                    task_deferred.append({"SOURCE_ID": task["SOURCE_ID"], "RACE_KEY": task["RACE_KEY"], **deferred})\n'
         '                    task_index += 1\n'
         '                    continue\n'),
    ]
    for anchor, replacement in changes:
        if source.count(anchor) != 1:
            raise ValueError('HOST_GUARD_COLLECTOR_CONTRACT')
        source = source.replace(anchor, replacement, 1)
    return source


class _SourceSaveExpired(Exception):
    pass


@lru_cache(maxsize=4)
def _native_snapshot_write(method):
    write = method.__globals__['_write_exclusive']
    if (hashlib.sha256(inspect.getsource(method).encode()).hexdigest()
            != '3fdf1fa45f91d7c482deead65bb2c426610a2126f8955e8543094305fffd5304'
            or hashlib.sha256(inspect.getsource(write).encode()).hexdigest()
            != '7a2af80b896b383e91996fda27fb6821ead4e001accc3af5ac4bf2d2a856ed1e'):
        raise ValueError('SOURCE_SAVE_UNREVIEWED_WRITER')
    return write


def _write_source_before_cutoff(path, data, native_write, fsync_dir, deadline, clock):
    owned = None

    class Target:
        def __getattr__(self, name):
            return getattr(path, name)

        def open(self, mode):
            nonlocal owned
            if mode != 'xb':
                raise ValueError('SOURCE_SAVE_EXPECTED_EXCLUSIVE')
            if clock() >= deadline:
                raise _SourceSaveExpired
            handle = path.open(mode)
            owned = os.fstat(handle.fileno())
            return handle

    try:
        # The original writer performs the actual exclusive write, fsync and
        # byte-for-byte readback on the final path. Its mtime is therefore its
        # true save time even if this process is killed right after the write.
        native_write(Target(), data)
        saved = path.lstat()
        if owned is None or not os.path.samestat(saved, owned):
            raise RuntimeError('SOURCE_SAVE_OWNERSHIP_CONFLICT')
        # Match the authority's exact float -> datetime rounding at the edge.
        if clock() >= deadline or datetime.fromtimestamp(saved.st_mtime, timezone.utc) >= deadline:
            raise _SourceSaveExpired
    except BaseException:
        # This runner serializes captures. Another exclusive writer cannot
        # replace a published path. Never unlink an existing or foreign inode.
        if owned is not None:
            if not os.path.samestat(path.lstat(), owned):
                raise RuntimeError('SOURCE_SAVE_OWNERSHIP_CONFLICT')
            path.unlink()
            fsync_dir(path.parent)
        raise


class _TimelySourceStore:
    def __init__(self, store, deadline, clock):
        self.store = store
        self.deadline = deadline
        self.clock = clock

    def __getattr__(self, name):
        return getattr(self.store, name)

    def commit_snapshot(self, stage, name, value, receipts):
        if self.clock() >= self.deadline:
            raise _SourceSaveExpired
        if stage != 'predeadline':
            raise ValueError('SOURCE_SAVE_STAGE')
        # Bind the guard only inside this single reviewed method invocation.
        # Its receipt verification and existing-file idempotency branch stay
        # intact. Other threads and independent stores keep the native writer.
        native = self.store.commit_snapshot.__func__
        write = _native_snapshot_write(native)
        def guarded(path, data):
            _write_source_before_cutoff(path, data, write, native.__globals__['_fsync_directory'],
                                        self.deadline, self.clock)
        scope = dict(native.__globals__, _write_exclusive=guarded)
        commit = types.FunctionType(native.__code__, scope, native.__name__,
                                    native.__defaults__, native.__closure__)
        return commit(self.store, stage, name, value, receipts)


def _isolate_late_saves(source):
    source = source.replace('        acquired: list[str] = []\n',
                            '        acquired: list[str] = []\n        late_captured = []\n', 1)
    source = source.replace('while task_index < len(plan) and len(acquired) < max_requests:',
                            'while task_index < len(plan) and len(acquired) + len(late_captured) < max_requests:', 1)
    source = source.replace('max_requests - len(acquired)', 'max_requests - len(acquired) - len(late_captured)')
    source = source.replace('            "ACQUIRED": acquired,\n',
                            '            "ACQUIRED": acquired,\n'
                            '            **({"LATE_CAPTURED": late_captured} if late_captured else {}),\n', 1)
    start = source.index('            _require(captured < deadline, "PREDEADLINE_CAPTURE_LATE")')
    end = source.index('            acquired.append(task["SOURCE_ID"]); task_index += 1', start)
    body = source[start:end]
    # Withdrawal proofs and ordinary inputs share the same native writer.
    body = body.replace('            _require(captured < deadline, "PREDEADLINE_CAPTURE_LATE")',
                        '            save_started = self.client.clock()\n'
                        '            if captured >= deadline or save_started >= deadline:\n'
                        '                raise _SourceSaveExpired\n'
                        '            target_store = _TimelySourceStore(self.store, deadline, self.client.clock)')
    body = body.replace('self.store, task, receipt, parsed["AVAILABILITY"]',
                        'target_store, task, receipt, parsed["AVAILABILITY"]')
    body = body.replace('parsed["AVAILABILITY"], self.client.clock()',
                        'parsed["AVAILABILITY"], save_started')
    anchor = 'self.store.commit_snapshot("predeadline", task["SOURCE_ID"], payload, [receipt])'
    if body.count(anchor) != 1:
        raise ValueError('SOURCE_SAVE_COLLECTOR_CONTRACT')
    body = body.replace(anchor, anchor.replace('self.store', 'target_store'))
    return (source[:start] + '            try:\n' + textwrap.indent(body, '    ')
            + '            except _SourceSaveExpired:\n'
            + '                late_captured.append(task["SOURCE_ID"])\n'
            + '                missed.append(task["SOURCE_ID"]); task_index += 1\n'
            + '                continue\n' + source[end:])


def _restricted_collector(original, selected, stop_at, *, early_capture=False, isolate_host=False, isolate_late=False):
    collector = inspect.unwrap(original)
    source = inspect.getsource(collector)
    if hashlib.sha256(source.encode()).hexdigest() not in COLLECTOR_SHAS:
        raise ValueError('CONTENT_RETRY_UNREVIEWED_COLLECTOR')
    anchor = '            task = plan[task_index]\n'
    if source.count(anchor) != 1:
        raise ValueError('CONTENT_RETRY_SOURCE_CONTRACT')
    if selected is not None:
        source = source.replace(anchor, anchor +
            '            if task["SOURCE_ID"] not in _retry_source_ids:\n'
            '                task_index += 1\n'
            '                continue\n'
            '            if self.client.clock() >= _retry_stop_at:\n'
            '                break\n', 1)
    namespace = dict(collector.__globals__)
    namespace.update(_retry_source_ids=frozenset(selected or []), _retry_stop_at=stop_at)
    if early_capture:
        from predeadline_capture_window_v1 import effective_due
        anchor = '            deadline = _parse_jst(task["MUST_FINISH_BEFORE_JST"])\n'
        if source.count(anchor) != 1:
            raise ValueError('EARLY_CAPTURE_COLLECTOR_CONTRACT')
        source = source.replace(anchor, anchor+'            due = _capture_due(due, deadline)\n', 1)
        namespace['_capture_due'] = effective_due
        if isolate_host and selected is None:
            anchor = '            acquired.append(task["SOURCE_ID"]); task_index += 1\n'
            if source.count(anchor) != 1:
                raise ValueError('URGENT_CAPTURE_COLLECTOR_CONTRACT')
            source = source.replace(anchor, anchor+
                '            if _urgent_handoff(self.store, task, deadline, self.client.clock(),\n'
                '                    plan[task_index:], eligible, cancelled_days, max_requests - len(acquired),\n'
                '                    acquired=acquired, plan=plan):\n'
                '                urgent_remaining = max_requests - len(acquired)\n'
                '                break\n', 1)
            source = source.replace('        task_index = 0\n',
                '        urgent_remaining = 0\n        task_index = 0\n', 1)
            source = source.replace('            "ACQUIRED": acquired,\n',
                '            "ACQUIRED": acquired,\n            **({"WARM_REMAINING": urgent_remaining} if urgent_remaining else {}),\n', 1)
            namespace['_urgent_handoff'] = urgent_pair_handoff
    if isolate_late:
        source = _isolate_late_saves(source)
        namespace.update(_SourceSaveExpired=_SourceSaveExpired, _TimelySourceStore=_TimelySourceStore)
    if isolate_host:
        source = _isolate_host(source)
        from predeadline_refusal_evidence_v1 import observe
        from predeadline_input_health_v1 import verified_cancelled_venue_days
        namespace['_cancelled_days'] = verified_cancelled_venue_days
        namespace['_observe_refusal'] = observe
        namespace['_host_guard'] = official_host_guard
        namespace['_capture_pause'] = capture_pause
    exec(compile(textwrap.dedent(source), collector.__code__.co_filename,
                 'exec'), namespace)
    restricted = namespace[collector.__name__]
    # inspect.getsource unwraps @wraps, but __globals__ belongs to the wrapper.
    # Compile in the collector's namespace, then retain the authority boundary
    # around the second call as well. Never mutate the frozen function or cells.
    if original is collector:
        return restricted
    if (not getattr(original, '_g11_daily_authority_boundary', False)
            or getattr(original, '__wrapped__', None) is not collector
            or not original.__closure__):
        raise ValueError('CONTENT_RETRY_UNREVIEWED_BOUNDARY')
    cells = original.__closure__
    if sum(cell.cell_contents is collector for cell in cells) != 1:
        raise ValueError('CONTENT_RETRY_BOUNDARY_CLOSURE')
    replacement = types.FunctionType(
        original.__code__, original.__globals__, original.__name__,
        original.__defaults__, tuple(
            types.CellType(restricted) if cell.cell_contents is collector else cell
            for cell in cells))
    replacement.__kwdefaults__ = original.__kwdefaults__
    return wraps(restricted)(replacement)


def merge_attempts(first, second):
    """Keep the normal return contract; resolved rejection evidence stays on disk."""
    result = dict(first)
    acquired = set(second['ACQUIRED'])
    if first.get('LATE_CAPTURED') or second.get('LATE_CAPTURED'):
        result['LATE_CAPTURED'] = first.get('LATE_CAPTURED', []) + second.get('LATE_CAPTURED', [])
    unavailable_races = {
        row['RACE_KEY'] for row in second['UNAVAILABLE']
        if row.get('REASON') == 'OFFICIAL_WITHDRAWAL_UNSUPPORTED_FIELD_SIZE'
        and isinstance(row.get('RACE_KEY'), str)
        and re.fullmatch(r'\d{8}-(?:0[1-9]|1[0-9]|2[0-4])-(?:0[1-9]|1[0-2])', row['RACE_KEY'])
        and row['RACE_KEY'][:8] >= '20261111'
        and row.get('SOURCE_ID') in {
            'beforeinfo-' + row['RACE_KEY'], 'odds3t-' + row['RACE_KEY']}
        and isinstance(row.get('AVAILABILITY_SNAPSHOT_SHA256'), str)
        and re.fullmatch(r'[a-f0-9]{64}', row['AVAILABILITY_SNAPSHOT_SHA256'])
    }
    for key in ('ACQUIRED', 'MISSED'):
        result[key] = list(dict.fromkeys(first[key] + second[key]))
    for key in ('SKIPPED', 'REJECTED', 'TASK_DEFERRED', 'RETRYABLE_FAILURES', 'UNAVAILABLE'):
        merged = {row['SOURCE_ID']: row for row in first[key] + second[key]}
        result[key] = [row for sid, row in merged.items()
                       if (key == 'SKIPPED' or sid not in acquired)
                       and not (key in ('REJECTED', 'TASK_DEFERRED')
                           and row.get('RACE_KEY') in unavailable_races
                           and sid in {'beforeinfo-' + row['RACE_KEY'],
                                       'odds3t-' + row['RACE_KEY']})]
    result['DEFERRED'] = second['DEFERRED'] or first['DEFERRED']
    if result['MISSED']:
        result['STATUS'] = 'PARTIAL_MISSED_NOT_PROMOTED'
    return result


def resume_at_host_release(first, plan, runner, capture, max_requests, now):
    """Use the existing worker only when the official pause is about to expire."""
    from predeadline_input_health_v1 import host_pause
    from predeadline_capture_window_v1 import effective_due
    pause = host_pause(first['DEFERRED'], now.date().isoformat(), now)
    available = max_requests - len(charged_sources(first))
    if not pause or available <= 0 or first['ACQUIRED'] or first['RETRYABLE_FAILURES'] or first['REJECTED']:
        return None
    release = datetime.fromisoformat(first['DEFERRED']['RETRY_AT_JST'])
    delay = (release - now).total_seconds()
    if delay > MAX_HOST_RESUME_WAIT_SECONDS or release.date() != now.date():
        return None
    def eligible_at(at):
        for task in plan:
            due = datetime.fromisoformat(task['DUE_AT_JST'])
            deadline = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
            if effective_due(due, deadline) <= at < deadline:
                saved = runner.store.root / 'snapshots' / 'predeadline' / (task['SOURCE_ID'] + '.json')
                if not saved.exists():
                    return True
        return False
    # The shared alternate selector runs only after this primary collector
    # returns. Do not sleep through its final open slot for another race.
    held = {(row.get('SOURCE_ID'), row.get('RACE_KEY')) for row in first.get('TASK_DEFERRED', ())
            if row.get('REASON') == 'HOST_PAUSED'}
    for task in plan:
        if (task['SOURCE_ID'], task['RACE_KEY']) not in held:
            continue
        deadline = datetime.fromisoformat(task['MUST_FINISH_BEFORE_JST'])
        close = deadline - timedelta(seconds=10)
        if datetime.fromisoformat(task['DUE_AT_JST']) <= now < close <= release:
            _report('YIELD_TO_OPEN_FALLBACK', race_key=task['RACE_KEY'],
                    official_release_jst=pause['retry_at_jst'])
            return first
    if not eligible_at(release):
        return None
    _report('WAIT_FOR_HOST_RELEASE', retry_at_jst=pause['retry_at_jst'])
    runner.sleeper(delay)
    wake = runner.client.clock()
    if wake < release or wake.date() != now.date() or not eligible_at(wake):
        return first
    # The original admission code rechecks host backoff, pacing, stored
    # receipts, daily limits and each deadline. It may defer again.
    second = capture(runner, max_requests=available, early_wait_seconds=0)
    result = merge_attempts(first, second)
    result['DEFERRED'] = second['DEFERRED']
    if 'WARM_REMAINING' in second:
        # This unrestricted pass inherited the entire unspent request budget.
        result['WARM_REMAINING'] = second['WARM_REMAINING']
    _report('HOST_RELEASE_CHECK', acquired=len(second['ACQUIRED']), deferred=bool(second['DEFERRED']))
    return result


def collect_with_retry(original, runner, *, max_requests, early_wait_seconds, early_capture=False):
    isolate = early_wait_seconds == 0 and runner.client.clock().date().isoformat() >= '2026-11-18'
    isolate_late = isolate and runner.client.clock().date() >= date(2026, 12, 4)
    capture = (_restricted_collector(original, None, None, early_capture=early_capture,
                                   isolate_host=isolate, isolate_late=isolate_late)
               if early_capture or isolate else original)
    first = capture(runner, max_requests=max_requests,
                     early_wait_seconds=early_wait_seconds)
    # The existing nowait caller must opt in. Other callers retain their policy.
    if early_wait_seconds != 0:
        return first
    if early_capture and os.environ.get('G11_WARM_CAPTURE_REMAINING'):
        first = resume_at_warm_due(first, runner, capture, max_requests)
    if isolate and first['REJECTED'] and runner.client.clock().date() >= PACED_CAPTURE_FROM:
        state = runner.store.ledger.state()
        for item in first['REJECTED']:
            retry_at = content_retry_at(state, item['SOURCE_ID'])
            if retry_at is not None:
                item['RETRY_AT_JST'] = retry_at.isoformat(timespec='seconds')
        _report('CONTENT_COOLDOWN', sources=len(first['REJECTED']), acquired=len(first['ACQUIRED']))
        return first
    try:
        if first['ACQUIRED']:
            _report('PUBLICATION_READY', acquired=len(first['ACQUIRED']))
            return arm_normal_warm(first, runner, max_requests, early_capture=early_capture)
        morning = runner.store.load_verified_snapshot('morning', 'official-day-input')
        plan = morning['SNAPSHOT']['PAYLOAD']['PREDEADLINE_PLAN']
        now = runner.client.clock()
        selected, delay, status = select_retry(first, plan, now,early_capture=early_capture)
    except (KeyError, TypeError, ValueError) as exc:
        _report('SELECTION_SKIPPED', error_type=type(exc).__name__)
        return first
    if early_capture and first['DEFERRED'] and now.date().isoformat() >= '2026-11-18':
        resumed = resume_at_host_release(first, plan, runner, capture, max_requests, now)
        if resumed is not None:
            return arm_normal_warm(resumed, runner, max_requests, early_capture=early_capture)
    available = max_requests - len(charged_sources(first))
    if available <= 0:
        return first
    if not selected:
        _report(status)
        return first
    _report('WAIT', source_ids=selected, wait_seconds=delay)
    if delay:
        runner.sleeper(delay)
    now = runner.client.clock()
    # A delayed wake-up must not turn the bounded retry into a last-second run.
    selected_after_wait, _, status = select_retry(first, plan, now,early_capture=early_capture)
    if selected_after_wait != selected:
        _report('WAKEUP_SKIPPED', reason=status)
        return first
    restricted = _restricted_collector(original, selected,
        now + timedelta(seconds=RETRY_START_WINDOW_SECONDS),early_capture=early_capture,
        isolate_host=isolate, isolate_late=isolate_late)
    second = restricted(runner, max_requests=min(available, MAX_RETRY_SOURCES),
                        early_wait_seconds=0)
    _report('ATTEMPTED_ONCE', source_ids=selected, acquired=second['ACQUIRED'],
            unresolved=[row['SOURCE_ID'] for row in second['REJECTED'] + second['TASK_DEFERRED']],
            unavailable=second['UNAVAILABLE'], missed=second['MISSED'])
    return merge_attempts(first, second)


@contextmanager
def bounded_content_retry(*, early_capture=False):
    from g11.canonical.official_pipeline import CanonicalRunner
    original = CanonicalRunner.run_due_predeadline
    source = inspect.getsource(original)
    if hashlib.sha256(source.encode()).hexdigest() not in COLLECTOR_SHAS:
        _report('UNREVIEWED_SOURCE_UNCHANGED')
        yield
        return

    @wraps(original)
    def bounded(self, *, max_requests=48, early_wait_seconds=300):
        from predeadline_capture_window_v1 import enabled
        advance = (early_capture and early_wait_seconds == 0
            and enabled(self.client.clock())
            and getattr(CanonicalRunner,'_g11_ten_minute_odds_window',False))
        warm = os.environ.get('G11_WARM_CAPTURE_REMAINING')
        if warm:
            if not advance or not re.fullmatch('[1-7]', warm):
                raise ValueError('URGENT_REMAINDER_BUDGET')
            max_requests = min(max_requests, int(warm))
        if advance:
            _report('TEN_MINUTE_CAPTURE',capture_lead_minutes=10,
                    saved_plan_rewritten=False,clock_shift_seconds=0)
        from predeadline_refusal_evidence_v1 import observe_responses
        from live_refusal_recovery_v1 import durable_refusal_admission
        with durable_refusal_admission(self), observe_responses(self.client):
            return collect_with_retry(original, self, max_requests=max_requests,
                                      early_wait_seconds=early_wait_seconds,early_capture=advance)

    CanonicalRunner.run_due_predeadline = bounded
    _report('ADAPTER_APPLIED')
    try:
        yield
    finally:
        CanonicalRunner.run_due_predeadline = original


if __name__ == '__main__':
    try:
        resume_warm()
    except Exception:
        print('::warning title=G11 warm LIVE capture incomplete::Same-day acquisition and its request ledger will resume from persisted state.', flush=True)
        raise


