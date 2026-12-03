"""Read an existing prediction's bound publisher packets for LIVE and NIGHT."""
from datetime import datetime
from hashlib import sha256
import inspect
import re

from morning_race_isolation_v1 import replace_pinned

NATIONAL_READER = '656aec05d3fafb2f50f54d0a8de109220db0da40eac7172d5b36b0b740611cdb'


def bound_inputs(official, store, key, payload, receipts, national_market, national_before):
    """Recheck the exact original parents, even when national input arrived later."""
    require = official._require
    require(re.fullmatch(r'\d{8}-(?:0[1-9]|1\d|2[0-4])-(?:0[1-9]|1[0-2])', key)
            and key[:8] >= '20261203', 'SAVED_PUBLISHER_RACE')
    morning = store.load_verified_snapshot('morning', 'official-day-input')
    day = morning['SNAPSHOT']['PAYLOAD']
    require(morning['SNAPSHOT_SHA256'] == payload['MORNING_INPUT_SNAPSHOT_SHA256']
            and day['OPERATIONAL_DATE_JST'].replace('-', '') == key[:8], 'SAVED_PUBLISHER_MORNING')
    ends = {task['MUST_FINISH_BEFORE_JST'] for task in day['PREDEADLINE_PLAN']
            if task['RACE_KEY'] == key}
    require(len(ends) == 1, 'SAVED_PUBLISHER_DEADLINE')
    cutoff = datetime.fromisoformat(ends.pop())
    require(cutoff.strftime('%Y%m%d %z') == key[:8] + ' +0900', 'SAVED_PUBLISHER_JST')
    preview = official.PUBLISHED_PREVIEW
    market_reader = official.VENUE_MARKET
    # Before and market may come from different approved publishers.
    if national_market:
        require(len(national_market) == 1, 'NIGHT_ODDS_RECEIPT_CARDINALITY')
        market = store.load_verified_snapshot('predeadline', 'odds3t-' + key)
    else:
        market = market_reader.recheck(store, key, cutoff, preview.race_roster(day, key))
    require(market['SNAPSHOT_SHA256'] == payload['ODDS_SNAPSHOT_SHA256'], 'SAVED_PUBLISHER_ODDS_SHA')
    market_sources = market['SNAPSHOT']['SOURCE_RECEIPTS']
    require(len(market_sources) == 1 and (market_sources == national_market if national_market
            else market_reader.source_matches(market_sources[0], key)), 'SAVED_PUBLISHER_ODDS_ORIGIN')

    before = preview.load_beforeinfo(store, key, cutoff, payload['BEFOREINFO_SNAPSHOT_SHA256'])
    before_sources = before['SNAPSHOT']['SOURCE_RECEIPTS']
    require(before['SNAPSHOT_SHA256'] == payload['BEFOREINFO_SNAPSHOT_SHA256'] and before_sources,
            'SAVED_PUBLISHER_BEFORE_SHA')
    require(official.CanonicalRunner._combined_receipts(morning, before, market) == receipts,
            'SAVED_PUBLISHER_RECEIPT_BINDING')
    before_name = before['SNAPSHOT']['NAME']
    if before_name == 'beforeinfo-' + key:
        require(len(national_before) == 1 and before_sources == national_before, 'SAVED_PUBLISHER_BEFORE_ORIGIN')
        primary = national_before[0]
    else:
        # load_beforeinfo reparsed the publisher packet against the saved six-boat
        # roster. Its layout receipt is provenance, never an exhibition timestamp.
        before_payload = before['SNAPSHOT']['PAYLOAD']
        require(before_name == 'published-exhibition-' + key
                and all(r['SOURCE_ID'] == before_payload.get('LAYOUT_SOURCE_ID') for r in national_before),
                'SAVED_PUBLISHER_BEFORE_ROLE')
        data = [r for r in before_sources if r['SOURCE_ID'] != before_payload.get('LAYOUT_SOURCE_ID')]
        capture = datetime.fromisoformat(before_payload['CAPTURED_AT_JST'])
        matches = [r for r in data if datetime.fromisoformat(r['CAPTURED_AT_JST']) == capture
                   and datetime.fromisoformat(r['CAPTURED_AT_JST']).utcoffset() == cutoff.utcoffset()]
        require(matches and capture.utcoffset() == cutoff.utcoffset() and capture < cutoff,
                'SAVED_PUBLISHER_BEFORE_CLOCK')
        # The workbook has one response URL. Use a real member received at the
        # verified completion time and retain the full packet identity for NIGHT.
        primary = matches[-1]
    proof = {
        'MARKET_SOURCE_ID': market_sources[0]['SOURCE_ID'],
        'BEFOREINFO_SOURCE_IDS': [r['SOURCE_ID'] for r in before_sources],
        'BEFOREINFO_ANCHOR_SOURCE_ID': primary['SOURCE_ID'],
    }
    return market_sources, [primary], proof


def has_preview_packet(receipts):
    # A national beforeinfo receipt can serve solely as the venue layout
    # for a saved multi-resource exhibition. Route it through parent-SHA checks.
    return any(r['SOURCE_ID'].startswith(('published-preview-', 'boatcast-preview-')) for r in receipts)


def adapt_reader(official):
    original = getattr(official, '_validated_odds_archive_record', None)
    if original is None or sha256(inspect.getsource(original).encode()).hexdigest() != NATIONAL_READER:
        return original
    return replace_pinned(original, NATIONAL_READER, [
        ('    _require(len(odds_receipts) == 1, "NIGHT_ODDS_RECEIPT_CARDINALITY")\n    receipt = odds_receipts[0]\n', ''),
        ('    _require(\n        len(before_receipts) == 1',
         '    publisher_proof = None\n'
         '    if race_key[:8] >= "20261203" and (not odds_receipts or not before_receipts or _has_preview(receipts)):\n'
         '        odds_receipts, before_receipts, publisher_proof = _bound_inputs(\n'
         '            _official, store, race_key, payload, receipts, odds_receipts, before_receipts)\n'
         '    _require(len(odds_receipts) == 1, "NIGHT_ODDS_RECEIPT_CARDINALITY")\n'
         '    receipt = odds_receipts[0]\n'
         '    _require(\n        len(before_receipts) == 1'),
        ('    return {\n        "RACE_KEY": race_key,',
         '    return {\n        **({"PUBLISHED_INPUT_PROVENANCE": publisher_proof} if publisher_proof else {}),\n'
         '        "RACE_KEY": race_key,'),
    ], {'_bound_inputs': bound_inputs, '_official': official, '_has_preview': has_preview_packet})
