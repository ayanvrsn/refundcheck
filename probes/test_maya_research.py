import json
import unittest
from urllib.parse import parse_qs, urlsplit

from probes.maya_research import summarize


def action(out, date=0, status='success'):
    return {'type': 'refund', 'status': status, 'out': out, 'date': str(date)}


def leg(asset='ZEC.ZEC', amount='1234567', address='example address'):
    return {'coins': [{'asset': asset, 'amount': amount}], 'address': address, 'txID': 'example txid'}


class MayaResearchTests(unittest.TestCase):
    def test_counts_only_native_outbound_and_never_exports_raw_fields(self):
        pages = [
            {'actions': [action([leg(), leg(asset='BTC.BTC')]), action([leg(address='')], date=1)],
             'meta': {'nextPageToken': 'private test token'}},
            {'actions': [action([leg(), leg(asset='BTC.BTC')]), action([leg(amount='0')], date=2),
                         action([leg()], status='pending'), action([leg(asset='BTC.BTC')], date=3)],
             'meta': {}},
        ]
        queries = []

        def get(url):
            queries.append(parse_qs(urlsplit(url).query))
            return pages.pop(0)

        report = summarize(get)
        self.assertEqual(queries[0], {'type': ['refund'], 'asset': ['ZEC.ZEC'], 'limit': ['50']})
        self.assertEqual(queries[1], {**queries[0], 'nextPageToken': ['private test token']})
        self.assertEqual(report['page_sizes'], [2, 4])
        self.assertEqual(report['unique_action_records'], 5)
        self.assertEqual(report['counts'], {
            'successful_refund_actions': 4,
            'actions_with_native_zec_outbound': 3,
            'native_zec_outbound_legs': 3,
            'legs_with_public_address': 2,
            'legs_with_public_positive_amount': 2,
            'legs_with_both': 1,
        })
        self.assertEqual(report['receiver_kinds'], {'missing': 1, 'unrecognized_mainnet_address': 2})
        for private in ('example address', 'example txid', '1234567', 'private test token'):
            self.assertNotIn(private, json.dumps(report))

    def test_empty_page_stops_without_cursor(self):
        queries = []

        def get(url):
            queries.append(url)
            return {'actions': [], 'meta': {}}

        report = summarize(get)
        self.assertEqual(len(queries), 1)
        self.assertEqual(report['unique_action_records'], 0)
        self.assertIsNone(report['oldest_action_utc'])
