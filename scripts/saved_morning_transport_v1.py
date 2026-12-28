"""Reproject an already sealed morning without acquisition or inference."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import sys

from daily_runtime_bootstrap_v1 import retained_module


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


# A fully sealed but unpublished 216-row morning. Reuse the checked source
# and metadata from the failed delivery. No admission from an older archive.
SAVED_DAY = '2026-12-29'
SAVED_FEED = 'b702bf1abf476bd8897ac94739976812a9c28771dc91e17bf0c52276a8a9d9a0'
SAVED_AUTHORITY = 'cb742f4d678482538d11e5c183342ab90618840e7e06c9ac9cd28d9cbea3df64'
SAVED_SOURCE = '2d2c273d39a855eaccdab7c2ff4540d65b3c5b68'


def check_saved_day(state, day):
    """Check the original saved state only if a new publication is needed."""
    if day != SAVED_DAY:
        return False
    path = state / 'relay-state.json'
    require(path.is_file() and not path.is_symlink(), 'SAVED_STATE_MISSING')
    meta = json.loads(path.read_bytes())
    require(meta.get('OPERATIONAL_DATE_JST') == SAVED_DAY and meta.get('MORNING_COMPLETE') is True
            and meta.get('LAST_PHASE') == 'MORNING' and meta.get('LAST_PUBLISHED_FEED_SHA256') == SAVED_FEED
            and not (state / 'rescue/boundary.json').exists(), 'SAVED_STATE_IDENTITY')
    impl = retained_module(state, SAVED_DAY)
    frozen = impl.load(state, SAVED_DAY)
    require(frozen['authority_sha256'] == SAVED_AUTHORITY and frozen['runtime_source_sha'] == SAVED_SOURCE,
            'SAVED_STATE_AUTHORITY')
    for phase, executed in [('MORNING', True), ('PREDEADLINE', False)]:
        bindings = impl.bindings(state, SAVED_DAY, phase)
        require(len(bindings) == 1 and bindings[0]['executed'] is executed, 'SAVED_STATE_BINDINGS')
        locks = impl.verify_locks(state, SAVED_DAY, phase, exact=True)
        require(locks == bindings[0]['lock_files'] and (locks or not executed), 'SAVED_STATE_LOCKS')
    return True


def pending_only(feed):
    """Remove the optional, unscored V1 presentation only. Never edit the source."""
    from copy import deepcopy
    view = deepcopy(feed)
    summary = view.pop('three_engine_comparison')
    schema = view['capabilities'].pop('three_engine_comparison')
    labels = {'p3', 'true_ai', 'abeken'}
    require(schema == summary['schema'] == 'G11_THREE_ENGINE_COMPARISON_V1'
            and summary['status'] == 'PREDICTIONS_ONLY' and summary['classifications']['PENDING'] == len(view['races'])
            and all(n == 0 for k,n in summary['classifications'].items() if k != 'PENDING')
            and set(summary['engines']) == labels and all(
                all(v[k] == 0 for k in ('settled_races','financial_races','investment','payout','profit'))
                for v in summary['engines'].values()), 'SAVED_SCORED_SUMMARY')
    empty = dict.fromkeys(('head_hit','second_evaluation_success','third_evaluation_success',
                           'trifecta_hit','investment','payout','profit','roi','miss_classification'))
    for row in view['races']:
        scores = row.pop('three_engine_score')
        parts = row.pop('abeken_score_breakdown', None)
        require(row.pop('three_engine_classification') == 'PENDING' and set(scores) == labels
                and row.get('predeadline') is None and row.get('result_trifecta') is None
                and row.get('payout') is None and not row.get('same_day_rescue_lock')
                and not row.get('late_reference'), 'SAVED_NON_MORNING_ROW')
        issuer = scores['abeken'].pop('authority')
        require(issuer in (None, 'V53_MORNING', 'BASELINE45_MORNING'), 'SAVED_UNEXPECTED_ISSUER')
        if parts is not None:
            require(parts.pop('authority') == issuer and set(parts) == {'baseline45','v53'},
                    'SAVED_AMBIGUOUS_BREAKDOWN')
        extra = [v for v in (parts or {}).values() if v is not None]
        for item in [*scores.values(), *extra]:
            require(item.pop('status') in ('NOT_ISSUED','PENDING') and item == empty,
                    'SAVED_NONEMPTY_SCORE')
    return view


def bounded_saved_view(feed, run_id):
    """Use the unchanged sender's exact serializer and rejection threshold."""
    import tempfile
    import hot_delta_transport_v1 as hot
    from morning_guard_v1 import verified
    verified(feed, SAVED_DAY, run_id)
    require(len(feed['races']) == 216 and feed['counts']['pending'] == 216 and feed['counts']['results'] == 0
            and feed['daily_runtime']['authority_sha256'] == SAVED_AUTHORITY
            and feed['source']['github_sha'] == SAVED_SOURCE
            and not set(feed).intersection({'SNAPSHOT_CLASS','same_day_rescue','final_accounting'}),
            'SAVED_MORNING_SCOPE')
    def fits(value):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candidate.json'
            path.write_bytes(hot.compact(value))
            try:
                hot.project_morning_base(path)
            except RuntimeError as exc:
                if not str(exc).startswith('HOT_BASE_OVER_BUDGET:'):
                    raise
                return False
            return path.stat().st_size <= hot.BASE_BUDGET
    if fits(feed):
        return feed
    view = pending_only(feed)
    if fits(view):
        print('G11_SAVED_MORNING_PENDING_COMPARISON_DEFERRED=216')
        return view
    # Keep all model flags and verify their scope against the shared model.
    common = view['abeken']
    flags = dict(reproduction_estimate=45, score_only=True, result_feedback_to_model=False,
                 p3_input_used=False, true_ai_input_used=False, market_odds_input_used=False)
    for row in view['races']:
        shadow = row.get('abeken_shadow')
        if shadow is None:
            continue
        require(shadow['model_version'] == common['current_model_version']
                and shadow['production_use'] is False and shadow['immutable_prediction_snapshots'] is True,
                'SAVED_MODEL_SCOPE')
        for key, expected in flags.items():
            global_key = 'current_reproduction_estimate' if key == 'reproduction_estimate' else key
            require(hot.compact(common[global_key]) == hot.compact(shadow[key]) == hot.compact(expected),
                    'SAVED_FLAGS_DIFFER')
    # Optional nulls only. In particular a real false strong_mark is data.
    trio = ('special_case_id', 'special_strength', 'strong_mark')
    ordinary = []
    for row in view['races']:
        if row.get('predeadline_exclusion_reason') is None:
            row.pop('predeadline_exclusion_reason', None)
        if all(k in row and row[k] is None for k in trio):
            for k in trio:
                del row[k]
            ordinary.append(row)
    print('G11_SAVED_MORNING_PENDING_COMPARISON_DEFERRED=216 EMPTY_SPECIAL_ROWS=' + str(len(ordinary)))
    if fits(view):
        return view
    # The frozen source renders the same labels in the signed caution.
    # Never change that text, scores, raw probability, evidence, model
    # metadata, or any special race. The first normal delta restores labels.
    import re
    kinds = []
    removed = 0
    for row in ordinary:
        c = row.get('trifecta_confidence')
        if not (isinstance(c, dict) and c.get('schema') == 'G11_P3_TRIFECTA_CONFIDENCE_V2'
                and c.get('race_id') == row['key'] and c.get('morning_or_live') == 'MORNING'
                and row.get('p3_logic_id') == 'CURRENT_GROWTH_P3' and row.get('p3_status') == 'PASS'
                and row.get('p3_snapshot') == 'MORNING'
                and re.fullmatch('[0-9a-f]{64}', str(row.get('p3_snapshot_sha256')))
                and row['p3_snapshot_sha256'] == row.get('p3_morning_snapshot_sha256')
                and isinstance(row.get('caution'), str)):
            continue
        label, raw = c.get('display_label'), c.get('raw_reference_label')
        if not isinstance(label, str) or not label or 'raw_reference_label' not in c:
            continue
        if raw is not None and (not isinstance(raw, str) or not raw):
            continue
        text = 'CURRENT成長型P3 / WAVE V2 / 3連単信頼度:' + label + (' / ' + raw if raw else '')
        if not (row['caution'] == text or row['caution'].startswith(text + ' / ')):
            continue
        del c['display_label'], c['raw_reference_label']
        removed += 1
        if ('formal_grade' in c and c['formal_grade'] is None and c.get('is_formal') is False
                and c.get('special_case_id') is None
                and ((c.get('status') == 'CALIBRATION_NOT_READY' and raw
                      and c.get('display_kind') == 'UNCALIBRATED_REFERENCE')
                     or (c.get('status') == 'ABSTAIN' and raw is None
                         and c.get('display_kind') == 'UNAVAILABLE'))):
            kinds.append(c)
    print('G11_SAVED_MORNING_REPEATED_LABELS=' + str(removed))
    if not fits(view):
        for c in kinds:
            del c['display_kind']
        print('G11_SAVED_MORNING_DERIVABLE_DISPLAY_KIND=' + str(len(kinds)))
        require(kinds and fits(view), 'SAVED_MORNING_STILL_OVERSIZE')
    verified(view, SAVED_DAY, run_id)
    return view


def project(state, day, source, output, run_id):
    check_saved_day(state, day)
    implementation = retained_module(state, day)
    authority = implementation.restore_source(state, day, source)
    implementation.verify_runtime(state, day, source)
    for phase in ('MORNING', 'PREDEADLINE'):
        implementation.verify_locks(state, day, phase, exact=True)
    sys.path.insert(0, str(source.resolve()))
    from g11.relay import v1 as relay
    from optional_display_isolation_v1 import isolate_optional_display
    from rescue_night_result_parser_v1 import official_input_compatibility
    store = state / 'store'
    before = relay._tree_sha(store)
    now = relay._now_jst()
    require(now.date().isoformat() == day, 'SAVED_MORNING_CURRENT_DAY')
    metadata = relay._metadata(state, day)
    require(metadata.get('MORNING_COMPLETE') is True, 'SAVED_MORNING_NOT_COMPLETE')
    require(not any((store / 'snapshots/predeadline').glob('*.json'))
            and not any((store / 'snapshots/night').glob('*.json')),
            'SAVED_MORNING_LATER_PHASE_EXISTS')
    def forbidden(*args, **kwargs):
        raise RuntimeError('SAVED_MORNING_NETWORK_OR_PREDICTION_FORBIDDEN')
    old_connect = socket.socket.connect
    socket.socket.connect = forbidden
    old_prepare = relay.prepare_prediction_models
    relay.prepare_prediction_models = forbidden
    try:
        morning = relay._morning_projection(store)
        publication = relay.current_growth_p3.load_locked_publication(store, morning, now)
        require(publication.get('READ_ONLY') is True, 'SAVED_MORNING_READ_ONLY')
        with official_input_compatibility(), isolate_optional_display(relay):
            feed = relay.build_feed(store, run_id=int(run_id), github_sha=authority['runtime_source_sha'],
                                   current_p3_publication=publication, relay_phase='morning')
    finally:
        socket.socket.connect = old_connect
        relay.prepare_prediction_models = old_prepare
    require(feed.get('stage') == 'MORNING' and feed.get('status') == 'PASS'
            and feed.get('operational_date_jst') == day, 'SAVED_MORNING_FEED_IDENTITY')
    require(relay._tree_sha(store) == before, 'SAVED_MORNING_STORE_CHANGED')
    for phase in ('MORNING', 'PREDEADLINE'):
        implementation.verify_locks(state, day, phase, exact=True)
    feed['daily_runtime'] = implementation.feed_binding(authority, 'MORNING')
    if day == SAVED_DAY:
        require(metadata.get('LAST_PUBLISHED_FEED_SHA256') == SAVED_FEED, 'SAVED_MORNING_METADATA')
        feed = bounded_saved_view(feed, run_id)
    output.parent.mkdir(parents=True, exist_ok=True)
    relay._write_json(output, feed)
    print(json.dumps({'status':'PASS','races':len(feed['races']),
        'authority_sha256':authority['authority_sha256'],
        'feed_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),
        'prediction_recalculation':0,'official_http':0,'store_changed':False},sort_keys=True))
    return feed


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--state-root', type=Path, required=True)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--day', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--run-id', required=True)
    args = parser.parse_args()
    project(args.state_root.resolve(), args.day, args.source_root.resolve(), args.output.resolve(), args.run_id)
