"""Summarize public Midgard refund records without exporting record identifiers."""
import json
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlencode

from . import zcash_addr
from .maya_live import MIDGARD, NATIVE_ZEC
from .tidepool_live import fetch

ENDPOINT = MIDGARD.split('?')[0]
QUERY = {'type': 'refund', 'asset': NATIVE_ZEC, 'limit': 50}


def receiver_kind(address):
    if not isinstance(address, str) or not address.strip():
        return 'missing'
    receiver = zcash_addr.classify(address)
    if receiver['valid'] and receiver['network'] == 'main':
        return receiver['kind']
    return 'unrecognized_mainnet_address'


def amount_present(coins):
    for coin in coins:
        amount = coin.get('amount')
        if isinstance(amount, str) and amount.isascii() and amount.isdecimal() and int(amount) > 0:
            return True
    return False


def summarize(get=fetch):
    actions = {}
    token = None
    page_sizes = []
    for _ in range(2):
        query = {**QUERY, 'nextPageToken': token} if token else QUERY
        page = get(f'{ENDPOINT}?{urlencode(query)}')
        rows = page['actions']
        if not isinstance(rows, list) or len(rows) > QUERY['limit']:
            raise ValueError('Unexpected Midgard page size or format.')
        page_sizes.append(len(rows))
        for action in rows:
            actions[json.dumps(action, sort_keys=True)] = action
        token = page['meta'].get('nextPageToken')
        if not token:
            break

    counts = Counter(dict.fromkeys([
        'successful_refund_actions', 'actions_with_native_zec_outbound',
        'native_zec_outbound_legs', 'legs_with_public_address',
        'legs_with_public_positive_amount', 'legs_with_both',
    ], 0))
    kinds = Counter()
    for action in actions.values():
        if action['type'] != 'refund' or action['status'] != 'success':
            continue
        counts['successful_refund_actions'] += 1
        has_native_outbound = False
        for leg in action['out']:
            coins = [coin for coin in leg['coins'] if coin['asset'] == NATIVE_ZEC]
            if not coins:
                continue
            has_native_outbound = True
            counts['native_zec_outbound_legs'] += 1
            kind = receiver_kind(leg.get('address'))
            kinds[kind] += 1
            has_address = kind != 'missing'
            has_amount = amount_present(coins)
            counts['legs_with_public_address'] += has_address
            counts['legs_with_public_positive_amount'] += has_amount
            counts['legs_with_both'] += has_address and has_amount
        counts['actions_with_native_zec_outbound'] += has_native_outbound

    dates = [int(action['date']) for action in actions.values()]
    return {
        'source': f'{ENDPOINT}?{urlencode(QUERY)}',
        'page_sizes': page_sizes,
        'unique_action_records': len(actions),
        'oldest_action_utc': action_day(min(dates)) if dates else None,
        'newest_action_utc': action_day(max(dates)) if dates else None,
        'counts': dict(counts),
        'receiver_kinds': dict(sorted(kinds.items())),
    }


def action_day(timestamp_ns):
    return datetime.fromtimestamp(timestamp_ns // 1_000_000_000, timezone.utc).date().isoformat()


if __name__ == '__main__':
    print(json.dumps(summarize(), indent=2))
