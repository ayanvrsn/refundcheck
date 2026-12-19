"""Regression gate for RefundCheck's locally saved, redacted regtest decision."""
import argparse
import json
from pathlib import Path

FIELDS = {
    'schema', 'source', 'receiptConfirmed', 'shieldedOutput',
    'providerConfidentiality', 'requireProviderPrivacy',
    'selectedPolicyPassed', 'walletAction',
}

def unique(pairs):
    data = {}
    for name, value in pairs:
        if name in data:
            raise ValueError('duplicate JSON key')
        data[name] = value
    return data

def verdict(data):
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError('expected exactly the redacted decision fields')
    if data['schema'] != 'refundcheck.replay-decision.v1' or data['source'] != 'recorded-regtest':
        raise ValueError('unsupported decision source or schema')
    flags = ('receiptConfirmed', 'shieldedOutput', 'providerConfidentiality',
             'requireProviderPrivacy', 'selectedPolicyPassed')
    if any(data[key] is not None and type(data[key]) is not bool for key in flags):
        raise ValueError('decision flags must be true, false, or null')
    can_review = all(data[key] is True for key in flags[:3])
    expected = 'review-before-promising' if can_review else 'do-not-promise-private-refund'
    if data['walletAction'] != expected:
        raise ValueError('wallet action conflicts with the evidence flags')
    strict_pass = data['requireProviderPrivacy'] is True and data['selectedPolicyPassed'] is True
    return 'ready-for-review' if strict_pass and can_review else 'hold'

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('decision', type=Path, help='Redacted local decision JSON')
    parser.add_argument('--expect', choices=('hold', 'ready-for-review'),
                        default='ready-for-review', help='Expected baseline for this test')
    args = parser.parse_args()
    try:
        with args.decision.open('rb') as file:
            raw = file.read(4097)
        if len(raw) > 4096:
            raise ValueError('decision file exceeds 4096 bytes')
        result = verdict(json.loads(raw.decode('utf-8'), object_pairs_hook=unique))
    except (OSError, UnicodeError, ValueError, RecursionError):
        print('INPUT ERROR: expected a valid redacted RefundCheck decision.')
        return 2
    matches = result == args.expect
    print(f"REGRESSION {'PASS' if matches else 'FAIL'}: expected {args.expect}, got {result}")
    return 0 if matches else 1

if __name__ == '__main__':
    raise SystemExit(main())
