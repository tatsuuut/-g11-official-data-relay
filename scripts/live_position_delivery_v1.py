"""Publish the frozen WILD position packet after the independent P3/V53 fast sends."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

JST = timezone(timedelta(hours=9))
EFFECTIVE = '2026-12-05'


def require(ok, label):
    if not ok:
        raise ValueError('WILD_LIVE_POSITION_' + label)


def packet_dir(store, day):
    return store / 'g11/wild-pack-oos/pre_race' / day


def open_exhibitions(store, day, plan, eligible, now):
    """File presence only schedules work. The native reader verifies the source before scoring."""
    if now.utcoffset() != timedelta(hours=9) or now.date().isoformat() != day or day < EFFECTIVE:
        return set()
    from predeadline_capture_window_v1 import effective_due
    live = store / 'snapshots/predeadline'
    result = set()
    for row in plan:
        key = row.get('RACE_KEY')
        if row.get('KIND') != 'BEFOREINFO' or key not in eligible:
            continue
        require(re.fullmatch(day.replace('-', '') + r'-(?:0[1-9]|1[0-9]|2[0-4])-(?:0[1-9]|1[0-2])', key)
                and row.get('SOURCE_ID') == 'beforeinfo-' + key, 'PLANNED_RACE')
        due = datetime.fromisoformat(row['DUE_AT_JST'])
        end = datetime.fromisoformat(row['MUST_FINISH_BEFORE_JST'])
        if not effective_due(due, end) <= now < end or (packet_dir(store, day) / ('collection-packet-' + key + '.json')).exists():
            continue
        if any(p.is_file() and not p.is_symlink() for p in (
                live / ('beforeinfo-' + key + '.json'), live / ('published-exhibition-' + key + '.json'))):
            result.add(key)
    return result


def score(store, day, keys):
    from g11.canonical import official_pipeline as official
    from g11.wild_pack.v1 import runtime_orchestrator_v1 as wild
    from predeadline_capture_window_v1 import effective_due
    from predeadline_race_isolation_v1 import _collect_source, _compile, _replace, _report, COLLECT_SHAS

    # Reuse the relay's per-race cutoff, post-inference clock and atomic-write checks.
    # Do not call run_predeadline: its other responsibility is WILD_BET market attachment.
    def only_selected(source):
        loop = '    for race_key, race_tasks in sorted(tasks.items()):\n'
        source = _replace(_collect_source(source), 'if due <= now_jst < deadline:', 'if _effective_due(due, deadline) <= now_jst < deadline:')
        withdrawal = '        if predeadline_availability.load_verified(official_artifacts, race_key) is not None:\n            continue\n'
        source = _replace(source, withdrawal, '')
        source = _replace(source, '        attempted.append(race_key)\n        try:\n',
                          '        attempted.append(race_key)\n        try:\n'
                          '            if predeadline_availability.load_verified(official_artifacts, race_key) is not None:\n                continue\n')
        return _replace(source, loop, loop + '        if race_key not in _position_races:\n            continue\n')

    native = _compile(wild._collect_pre_race_packets, COLLECT_SHAS, only_selected, {
        '_position_races': keys, '_effective_due': effective_due,
        '_isolated_input_errors': (wild.pre_position.PreRacePositionError, wild.WildRuntimeOrchestratorError,
                                   official.PipelineError, OSError, ValueError, KeyError, TypeError),
        '_isolation_report': _report,
    })
    native(store, date.fromisoformat(day), store)


def run(mode, workspace, day, run_id):
    from g11.canonical import official_pipeline as official
    from g11.relay import daily_runtime_authority_v1 as daily, predeadline_critical_v1 as critical
    from daily_predeadline_authority_recovery_v1 import apply
    from rescue_night_result_parser_v1 import official_input_compatibility

    state = workspace / '.relay-state'
    store = state / 'store'
    metadata_path = state / 'relay-state.json'
    results_path = workspace / '.relay-output/result.json'
    metadata, result = [json.loads(path.read_bytes()) for path in (metadata_path, results_path)]
    gate = result['CRITICAL']
    require(gate == metadata.get('CRITICAL') and gate['OPERATIONAL_DATE'] == day
            and gate['LAST_CRITICAL_RUN_ID'] == run_id and gate['CRITICAL_CHECKPOINT_STATUS'] == 'PASS'
            and metadata.get('MORNING_COMPLETE') is True, 'CHECKPOINT')
    apply(daily, day)
    with official_input_compatibility():
        artifact = official.OfficialArtifactStore(store)
        morning = artifact.load_verified_snapshot('morning', 'official-day-input')
        plan = morning['SNAPSHOT']['PAYLOAD']
        require(plan['OPERATIONAL_DATE_JST'] == day, 'MORNING_DATE')
        _, eligible, _ = official.CanonicalRunner._formal_prediction_scope(morning, failure_prefix='WILD_POSITION_SCOPE')
        keys = open_exhibitions(store, day, plan['PREDEADLINE_PLAN'], set(eligible), datetime.now(JST))
        if mode == 'select' or not keys:
            return bool(keys)
        cert = daily.verify_runtime(state, day, workspace / '.g11-private')
        require(cert['authority_sha256'] == gate['AUTHORITY_SHA256']
                and cert['runtime_source_sha'] == gate['RUNTIME_SOURCE_SHA'], 'AUTHORITY')
        for phase in ('MORNING', 'PREDEADLINE'):
            daily.verify_locks(state, day, phase, exact=True)
        score(store, day, keys)
        written = sorted(k for k in keys if (packet_dir(store, day) / ('collection-packet-' + k + '.json')).is_file())
        daily.verify_locks(state, day, 'MORNING', exact=True)
        daily.verify_locks(state, day, 'PREDEADLINE', exact=True, allow_append=True)
        binding = daily.seal(state, day, 'PREDEADLINE')
        gate.update(WILD_PRE_RACE_LOCKED_BEFORE_DEADLINE=written, LAST_TIMELY_WILD_POSITION_COUNT=len(written),
                    AUTHORITY_BINDING_SHA256=binding['binding_sha256'], CRITICAL_CHECKPOINT_SHA=critical._tree_sha(store))
        metadata['CRITICAL'] = gate
        critical._atomic_json(results_path, result)
        critical._atomic_json(metadata_path, metadata)
        print('G11_WILD_PRE_RACE_POSITION_LOCKS=' + json.dumps(written), flush=True)
        return bool(written)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['select', 'score'])
    parser.add_argument('--day', required=True)
    args = parser.parse_args()
    workspace = Path(os.environ['GITHUB_WORKSPACE']).resolve()
    sys.path.insert(0, str(workspace / '.g11-private'))
    saved = run(args.mode, workspace, args.day, os.environ['GITHUB_RUN_ID'])
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        output.write(('due' if args.mode == 'select' else 'changed') + '=' + str(saved).lower() + '\n')


if __name__ == '__main__':
    main()
