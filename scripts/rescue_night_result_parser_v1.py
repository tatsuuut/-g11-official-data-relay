"""Read official L results with exhibition time and an empty course field.

The original six-boat, result, refund, date and payout validations stay active.
The parser adapter is restored before leaving the serial NIGHT call.
"""
from dataclasses import replace
import re

LATE_ROW=re.compile(
    r'^\s*(L[0-9]?)\s+([1-6])\s+(\d{4})\s+(.+?)\s+'
    r'(\d{1,3})\s+(\d{1,3})\s+(\d+\.\d{2})\s+L\s*\.\s+\.\s*\.\s*$'
)

def parse_night_results(text,target,official,parser,*,require_full_races=False):
    normalized=official._normalize(text)
    extra={}
    venues=list(re.finditer(r'(?m)^(\d{2})KBGN\s*$',normalized))
    for i,m in enumerate(venues):
        block=normalized[m.end():venues[i+1].start() if i+1<len(venues) else len(normalized)]
        races=list(official._K_RACE_RE.finditer(block))
        for j,r in enumerate(races):
            section=block[r.end():races[j+1].start() if j+1<len(races) else len(block)]
            for line in section.splitlines():
                match=LATE_ROW.fullmatch(line)
                if match:
                    key=(m[1],int(r[1]),int(match[2]))
                    if key in extra:raise ValueError('NIGHT_LATE_ROW_DUPLICATE')
                    extra[key]=(int(match[3]),float(match[7]),match[1])
    original=official._K_INVALID_ENTRY_RE
    class InvalidEntries:
        def match(self,line):return original.match(line) or LATE_ROW.fullmatch(line)
    try:
        official._K_INVALID_ENTRY_RE=InvalidEntries()
        results=parser(normalized,target,require_full_races=require_full_races)
    finally:official._K_INVALID_ENTRY_RE=original
    seen=set();output=[]
    for race in results:
        entries=[]
        for entry in race.entries:
            key=(race.venue_code,race.race_no,entry.boat)
            if key in extra:
                racer,exhibition,finish=extra[key]
                if entry.racer_number!=racer or entry.finish!=finish or entry.boat not in race.refund_boats:
                    raise ValueError('NIGHT_LATE_ROW_IDENTITY')
                entry=replace(entry,exhibition_time=exhibition)
                seen.add(key)
            entries.append(entry)
        output.append(replace(race,entries=tuple(entries)))
    if seen!=set(extra):raise ValueError('NIGHT_LATE_ROW_NOT_PARSED')
    return output


def morning_metadata_bridge(gate):
    """Admit validated isolation metadata without changing snapshot bytes."""
    import hashlib
    import inspect
    from morning_race_isolation_v1 import valid_quarantine
    original = gate.build_canonical_official_morning_input
    source = inspect.getsource(original)
    if hashlib.sha256(source.encode()).hexdigest() != '569abba9258f903f432be33b3e7905351e84b27f900251e9e5ecf61d3aaa59e1':
        return original  # A different source must keep its own admission rules.
    old = 'and set(payload)\n'
    if source.count(old) != 1:
        raise ValueError('MORNING_METADATA_BRIDGE_CONTRACT_CHANGED')
    source = source.replace(old, 'and _valid_quarantine(payload)\n'
        '        and (set(payload) - {"QUARANTINED_RACES", "RESULT_QUARANTINE"})\n', 1)
    if source.count('maximum_receipts=20,') != 1:
        raise ValueError('MORNING_RECEIPT_LIMIT_CONTRACT_CHANGED')
    source = source.replace('maximum_receipts=20,',
        'maximum_receipts=_receipt_limit(verified_snapshot),', 1)
    namespace = dict(original.__globals__)
    namespace['_valid_quarantine'] = valid_quarantine
    from morning_source_receipt_limit_v1 import receipt_limit
    namespace['_receipt_limit'] = receipt_limit
    exec(compile(source, original.__code__.co_filename, 'exec'), namespace)
    return namespace[original.__name__]


def invocation_receipt_bridge(verify_permit, admitted):
    """Preserve expanded saved-MORNING provenance for exact reviewed sources."""
    from functools import wraps
    import hashlib
    import inspect
    from morning_race_isolation_v1 import replace_pinned
    from morning_source_receipt_limit_v1 import admitted_digest_limit

    variants = {
        'db65b3a9f8885f95f4b8548717d5dee37e37aa67389606510f3487c6433f593e': (22, 2),
        '47b50fdbd74ba528b51bfabcc264ae3a14c5a9535f08a5a2b14c2ed688b4f79b': (26, 6),
    }
    digest = hashlib.sha256(inspect.getsource(verify_permit).encode()).hexdigest()
    if digest not in variants:
        return verify_permit
    def compile_bridge(function):
        source_digest = hashlib.sha256(inspect.getsource(function).encode()).hexdigest()
        if source_digest not in variants:
            raise ValueError('INVOCATION_RECEIPT_BRIDGE_SOURCE_CHANGED')
        ceiling, extras = variants[source_digest]
        return replace_pinned(function, source_digest, [
            ('2 <= len(source_hashes) <= 20', '2 <= len(source_hashes) <= _admitted_limit(payload, 0)'),
            (f'4 <= len(source_hashes) <= {ceiling}',
             f'4 <= len(source_hashes) <= _admitted_limit(payload, {extras})'),
        ], {'_admitted_limit': lambda payload, extra: admitted_digest_limit(
                payload, admitted, extra, variable_extra=(ceiling == 26 and extra == 6))})

    compiled = {}
    @wraps(verify_permit)
    def receipt_bound(*args, **kwargs):
        # Keep the actual wrapped function in one closure cell. The reviewed
        # input overlay can replace that cell while retaining this admission
        # bridge and its verified-MORNING cache. Compile after all sibling
        # admission shims have been installed so their bindings remain current.
        if verify_permit not in compiled:
            compiled[verify_permit] = compile_bridge(verify_permit)
        return compiled[verify_permit](*args, **kwargs)
    return receipt_bound


from contextlib import contextmanager
@contextmanager
def official_input_compatibility():
    from g11.canonical import official_pipeline as official
    from morning_race_isolation_v1 import adapted_morning, adapted_night_binding, adapted_schedule
    from racer_period_source_v1 import adapted_period_morning
    parser=official.parse_result_text
    schedule_parser=official.parse_schedule_text
    gate=official.FORMAL_GATE
    bridge=gate.build_canonical_official_morning_input
    invocation=official.FORMAL_ADAPTER
    verify_permit=invocation.verify_formal_p3_invocation
    morning=official.CanonicalRunner.run_morning
    night_binding=official._night_sg_race_keys_from_saved_b
    from saved_alternate_archive_v1 import adapt_reader
    archive_reader = getattr(official, '_validated_odds_archive_record', None)
    def adapted(text,target_date,*,require_full_races=False):
        return parse_night_results(text,target_date,official,parser,require_full_races=require_full_races)
    try:
        if archive_reader is not None:
            official._validated_odds_archive_record = adapt_reader(official)
        official.parse_result_text=adapted
        official.parse_schedule_text=adapted_schedule(official)
        compiled_bridge=morning_metadata_bridge(gate)
        admitted={}
        def admitted_bridge(verified):
            result=compiled_bridge(verified)
            admitted[result['G11_SNAPSHOT_SHA256']]=tuple(result['G11_SOURCE_SHA256'])
            return result
        gate.build_canonical_official_morning_input=admitted_bridge
        invocation.verify_formal_p3_invocation=invocation_receipt_bridge(verify_permit, admitted)
        official.CanonicalRunner.run_morning=adapted_period_morning(official,adapted_morning(official,parser))
        official._night_sg_race_keys_from_saved_b=adapted_night_binding(official,parser)
        from optional_display_isolation_v1 import isolate_optional_display
        from predeadline_capture_window_v1 import verified_odds_window
        with isolate_optional_display(), verified_odds_window(official):
            yield
    finally:
        if archive_reader is not None:
            official._validated_odds_archive_record = archive_reader
        official.parse_result_text=parser
        official.parse_schedule_text=schedule_parser
        gate.build_canonical_official_morning_input=bridge
        invocation.verify_formal_p3_invocation=verify_permit
        official.CanonicalRunner.run_morning=morning
        official._night_sg_race_keys_from_saved_b=night_binding


def run_missing_parent_cli(arguments):
    """Use the imported rescue module only for the verified new parent mode.

    Keep the retained CLI's arguments, two-failure cap, append-only failure
    receipts and result envelope. Normal delayed recovery keeps its old entry.
    """
    import argparse
    from datetime import datetime
    import json
    import os
    from pathlib import Path
    import sys
    import missing_morning_rescue_v1 as missing

    if '--state' not in arguments or '--date' not in arguments:
        return False
    state = Path(arguments[arguments.index('--state') + 1]).resolve()
    day = arguments[arguments.index('--date') + 1]
    if not missing.has_retained_parent(state, day):
        return False
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--date', required=True)
    parser.add_argument('--source-sha', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--run-id', type=int, required=True)
    parser.add_argument('--audit-only', action='store_true')
    args = parser.parse_args(arguments)
    failure_root = state / 'recovery-failures' / args.date
    if not args.audit_only and len(list(failure_root.glob('*.json'))) >= 2:
        raise RuntimeError('DELAYED_RECOVERY:BOUNDED_ATTEMPTS_EXHAUSTED')
    original_argv = sys.argv
    try:
        # Private imports cannot interpret these wrapper flags as another CLI.
        sys.argv = [original_argv[0]]
        with missing.scoped_runtime(state, args.date, Path.cwd(),
                origin=os.environ.get('G11_APP_ORIGIN', missing.SITE)) as recovery:
            if args.audit_only:
                from g11.relay import daily_runtime_authority_v1 as daily
                root = state / 'rescue'
                if not (root / 'feed.json').exists():
                    print(json.dumps({'RECOVERY_AUDIT': 'NO_SAVED_RECOVERY', 'date': args.date}))
                    return True
                cert = recovery.verify_boundary(root, args.date)
                feed = daily.json_file(root / 'feed.json')
                recovery.require(recovery.inventory(state / 'store/snapshots')
                    == cert['preserved_canonical_lock_files'], 'CANONICAL_LOCKS_CHANGED')
                rows = [r for r in feed['races'] if r.get('same_day_rescue_lock')]
                recovery.require(len(rows) == len({r['key'] for r in rows}), 'DUPLICATED_RACE')
                recovery.require(all(max(datetime.fromisoformat(r['same_day_rescue_lock'][k])
                    for k in ('p3_locked_at_jst', 'v4_locked_at_jst'))
                    < datetime.fromisoformat(r['deadline_jst']) for r in rows), 'LATE_SAVED_RACE')
                evidence = daily.json_file(root / 'generation-evidence.json')
                print(json.dumps({'RECOVERY_AUDIT': 'PASS', 'date': args.date,
                    'total_races': len(feed['races']), 'saved': len(rows),
                    'normal_lock_files': len(list((state / 'store/snapshots/morning').glob('*.json'))),
                    'missing': [{'key': r['key'], 'deadline': r['deadline_jst']} for r in feed['races']
                                if not r.get('same_day_rescue_lock')],
                    'first_generated': min(v['generated_at_jst'] for v in evidence['generated'].values()),
                    'last_saved': max(v['saved_at_jst'] for v in evidence['generated'].values()),
                    'receipts': [{k: r.get(k) for k in ('SOURCE_ID', 'CAPTURED_AT_JST', 'SHA256')}
                                 for r in evidence['receipts']],
                    'parent_authority_sha256': cert['parent_authority_sha256'], 'models_unchanged': True,
                    'canonical_locks_unchanged': True, 'same_day_results_used': False,
                    'delivery': daily.json_file(root / 'delivery.json')}, sort_keys=True))
                return True
            feed = recovery.run(state, args.date, args.output.resolve(), args.source_sha, args.run_id)
    except Exception as exc:
        if not args.audit_only:
            failure_root.mkdir(parents=True, exist_ok=True)
            receipt = failure_root / (str(args.run_id) + '.json')
            try:
                with receipt.open('x') as output:
                    output.write(json.dumps({'at_jst': missing.clock().isoformat(),
                        'reason': str(exc), 'source_sha': args.source_sha}) + '\n')
            except FileExistsError:
                pass
        raise
    finally:
        sys.argv = original_argv
    print(json.dumps({'STATUS': 'DELAYED_RECOVERY_SAVED', 'PHASE': 'SAME_DAY_RESCUE',
        'OPERATIONAL_DATE_JST': args.date, 'NORMAL_MORNING_LOCKS': 0,
        'DELAYED_RECOVERY_LOCKS': feed['same_day_rescue']['rescued_race_count'],
        'STATE_CHANGED': True, 'FEED_EMITTED': True, 'RESULTS_USED': False}, sort_keys=True))
    return True


def run_relay():
    """Apply the same official-input decoder to normal MORNING/NIGHT reads.

    Frozen source, model identity, prediction rules, clocks and LOCK gates are
    unchanged. Restore both parser references even when the relay fails.
    """
    import runpy
    import sys
    from pathlib import Path
    if sys.argv[1:2] not in (['--relay'], ['--delayed-recovery']):
        raise SystemExit('EXPECTED_RELAY_MODE')
    sys.path.insert(0, str(Path.cwd()))
    original_argv = sys.argv[:]
    target = 'g11.relay.v1'
    if original_argv[1] == '--delayed-recovery':
        # Install the retained rescue parser before wrapping it, so its
        # normalizer and the public input adapters both stay active.
        from g11.relay import rescue_entry_v2  # noqa: F401
        target = 'g11.relay.delayed_morning_recovery_v1'
    try:
        sys.argv = [target, *original_argv[2:]]
        print('G11_OFFICIAL_L_ROW_ADAPTER_V1:ACTIVE', file=sys.stderr)
        print('G11_MORNING_RACE_ISOLATION_V1:ACTIVE', file=sys.stderr)
        with official_input_compatibility():
            if original_argv[1] == '--delayed-recovery':
                if run_missing_parent_cli(original_argv[2:]):
                    return
                from repair_saved_morning_receipts_v1 import run_if_reviewed
                if run_if_reviewed(original_argv[2:]):
                    return
            if original_argv[1] == '--relay':
                from saved_morning_publication_20261109 import run_if_saved
                if run_if_saved(original_argv[2:]):
                    return
                # Use the same imported module that owns the isolated reader.
                from g11.relay import v1 as relay
                arguments = original_argv[2:]
                if '--phase' in arguments and arguments[arguments.index('--phase')+1] == 'night':
                    from g11.canonical import official_pipeline
                    from night_archive_continuity_v1 import isolated_night_archive
                    from isolated_research_runner_v1 import saved_exhibition_input_scope
                    state = Path(arguments[arguments.index('--state-root')+1]).resolve()
                    day = arguments[arguments.index('--operational-date')+1]
                    # Read already activated exhibition receipts with the same
                    # decoder used for their saved LIVE publication. This is a
                    # read-only scope; it cannot activate or acquire new input.
                    with saved_exhibition_input_scope(state, day), isolated_night_archive(official_pipeline):
                        return relay.main(arguments)
                return relay.main(arguments)
            runpy.run_module(target, run_name='__main__')
    finally:
        sys.argv = original_argv


if __name__ == '__main__':
    run_relay()

