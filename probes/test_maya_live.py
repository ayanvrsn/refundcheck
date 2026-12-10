"""Defensive checks for the live adapter using synthetic provider/observer replies."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from probes import maya_live
from probes.zcash_addr import _bech32_decode, _decode_unified, encode_unified
from refund_check import run_check

ROOT = Path(__file__).resolve().parents[1]
INBOUND = '1' * 64
REFUND = '2' * 64
BLOCK_HASH = '3' * 64


class LiveMayaTests(unittest.TestCase):
    def setUp(self):
        fixtures = json.loads((ROOT / 'examples/fixtures/addresses.json').read_bytes())['addresses']
        hrp, payload, _ = _bech32_decode(fixtures['ua-test-o'])
        self.address = encode_unified(_decode_unified(hrp, payload).items(), 'u')
        self.action = {
            'type': 'refund', 'status': 'success',
            'in': [{'txID': INBOUND, 'coins': [{'asset': 'ZEC.ZEC', 'amount': '40000'}]}],
            'out': [{'txID': REFUND, 'address': self.address, 'coins': [{'asset': 'ZEC.ZEC', 'amount': '38000'}]}],
        }
        confirmed = dict(blockHash=BLOCK_HASH, confirmations=12, isCanonical=True, status='confirmed')
        self.deposit = dict(confirmed, txid=INBOUND, blockHeight='100', outputs=[{'value': '40000'}])
        self.refund = dict(confirmed, txid=REFUND, blockHeight='102', outputs=[],
                           orchardActions=2, valueBalanceOrchardZat='-38000')
        self.get = Mock(side_effect={
            maya_live.MIDGARD + INBOUND: {'actions': [self.action]},
            maya_live.SCAN + INBOUND: self.deposit, maya_live.SCAN + REFUND: self.refund,
        }.__getitem__)

    def audit(self, receipt=None, rules=('received',)):
        return run_check({'stage': 'refund', 'provider': 'maya-mainnet', 'inboundTxid': INBOUND,
                          'requirements': list(rules), 'receipt': receipt}, get=self.get)

    def test_orchard_inflow_is_not_a_wallet_confirmation(self):
        report = self.audit()
        self.assertEqual(report['shieldedPoolInflowsZats'], {'orchard': 38000})
        self.assertEqual(report['checks']['provider-private']['state'], 'fail')
        self.assertEqual(report['exitCode'], 2)
        self.assertFalse(report['confirmedRefund'])
        self.assertEqual(self.get.call_count, 3)

    def test_ironwood_is_distinct_from_orchard(self):
        self.refund.update(orchardActions=0, valueBalanceOrchardZat='0',
                           ironwoodActions=2, valueBalanceIronwoodZat='-38000')
        self.assertEqual(self.audit()['shieldedPoolInflowsZats'], {'ironwood': 38000})

    def test_only_matching_wallet_notes_confirm_orchard_receipt(self):
        note = {'pool': 'orchard', 'txid': REFUND, 'outindex': 1, 'amountZat': 38000,
                'confirmations': 12, 'blockheight': 102}
        receipt = {'schema': 'refundcheck/shielded-wallet/v1', 'address': self.address,
                   'blockHash': BLOCK_HASH, 'notes': [note]}
        report = self.audit(receipt, rules=('shielded', 'received'))
        self.assertEqual(report['actualPool'], 'orchard')
        self.assertEqual(report['receiptEvidence'], 'local-wallet-export')
        self.assertEqual(report['exitCode'], 0)
        for field, value in [('outindex', 2), ('amountZat', 37999), ('blockheight', 101), ('pool', 'sapling')]:
            with self.subTest(field=field):
                bad_note = {**note, field: value}
                report = self.audit({**receipt, 'notes': [bad_note]})
                self.assertFalse(report['confirmedRefund'])
                self.assertEqual(report['checks']['received']['state'], 'fail')

    def test_amount_and_chronology_are_checked(self):
        self.refund['blockHeight'] = '99'
        with self.assertRaisesRegex(ValueError, 'predates'):
            self.audit()
        self.refund['blockHeight'] = '102'
        self.deposit['outputs'] = [{'value': '40001'}]
        with self.assertRaisesRegex(ValueError, 'deposit amount'):
            self.audit()
