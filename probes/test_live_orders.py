"""Exercise live-adapter decisions with genuine, signed network responses; no network calls."""
import copy
from datetime import datetime
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from refund_check import saved_request, signed
from probes import tidepool_live as live


def data(path):
    return json.loads((ROOT / path).read_text())


class LiveOrderTests(unittest.TestCase):
    def setUp(self):
        self.bundle = data('examples/tidepool-audit.json')
        self.address = self.bundle['depositAddress']
        self.wallet = data('evidence/tidepool/wallet-receipt.json')
        self.get = saved_request(self.bundle)
        self.quote = data('examples/new-unfunded-quote.json')

    def audit(self, receipt=None, rule='received'):
        return live.inspect_order(self.address, signed, [rule], receipt, self.get)

    def test_new_signed_order_before_deposit(self):
        earlier = datetime.fromisoformat(self.quote['timestamp'].replace('Z', '+00:00'))
        report = live.preflight(self.quote, signed, ['shielded'], now=earlier)
        self.assertEqual(report['quoteAmountZats'], 475000)
        self.assertFalse(report['expired'])
        self.assertEqual(report['exitCode'], 1)
        self.assertEqual(report['checks']['provider-private']['state'], 'unknown')

    def test_wrong_signature(self):
        self.quote['quoteRequest']['refundTo'] = self.address
        with self.assertRaisesRegex(ValueError, 'подпись'):
            live.preflight(self.quote, signed)

    def test_wrong_network_and_malformed_address(self):
        for value in ['1'+self.address, 'https://example.com/x', 'tm'+'u'*33]:
            self.assertFalse(live.transparent(value))
        self.quote['quoteRequest']['originAsset'] = 'nep141:zec.omft.near'
        with self.assertRaisesRegex(ValueError,'нативного'):
            live.preflight(self.quote, lambda _:None)

    def test_unknown_receiver_never_passes(self):
        # Unit-only change. No claim that Tidepool issued or accepts this address.
        q = copy.deepcopy(self.quote)
        q['quoteRequest']['refundTo'] = 'utest1-unclassified'
        self.assertEqual(live.preflight(q, lambda _:None, ['shielded'])['exitCode'], 2)

    def test_expired_quote_is_not_a_clearance(self):
        report = live.preflight(self.quote,signed,now=datetime.fromisoformat('2100-01-01T00:00:00+00:00'))
        self.assertTrue(report['expired'])
        self.assertEqual(report['exitCode'], 2)

    def test_no_receipt_keeps_public_findings(self):
        report = self.audit()
        self.assertTrue(report['confirmedRefund'])
        self.assertEqual(report['exitCode'], 2)
        self.assertEqual(report['checks']['shielded']['state'], 'fail')

    def test_matching_wallet_and_separate_policies(self):
        self.assertEqual(self.audit(self.wallet)['exitCode'], 0)
        self.assertEqual(self.audit(self.wallet, 'provider-private')['exitCode'],1)
        self.assertEqual(self.audit(self.wallet, 'shielded')['exitCode'],1)

    def test_wallet_amount_mismatch(self):
        self.wallet['amountZat'] -= 1
        self.assertEqual(self.audit(self.wallet)['exitCode'],1)

    def test_provider_short_refund_cannot_clear(self):
        status = self.get(live.BASE+'/v0/status?depositAddress='+self.address)
        status['swapDetails']['refundedAmount'] = '399999'
        for reason in ('PARTIAL_DEPOSIT', 'SWAP_FAILED'):
            with self.subTest(reason=reason):
                status['swapDetails']['refundReason'] = reason
                with self.assertRaisesRegex(ValueError, 'сумма меньше депозита'):
                    self.audit(self.wallet)

    def test_refund_cannot_predate_the_deposit(self):
        status = live.status_for(self.address, self.get)
        self.get(live.SCAN + live.refund_hash(status))['blockHeight'] = 1
        with self.assertRaisesRegex(ValueError, 'предшествует депозиту'):
            self.audit(self.wallet)

    def test_mixed_up_order(self):
        self.bundle['observations'][next(iter(self.bundle['observations']))]['correlationId']='wrong'
        with self.assertRaisesRegex(ValueError,'Идентификаторы'):
            self.audit(self.wallet)

    def test_missing_sweep_or_deposit_attribution(self):
        status = self.get(live.BASE+'/v0/status?depositAddress='+self.address)
        status['swapDetails']['originChainTxHashes'] = []
        with self.assertRaisesRegex(ValueError,'депозитов'):
            self.audit(self.wallet)

    def test_pending_and_success_are_not_refunds(self):
        status = self.get(live.BASE+'/v0/status?depositAddress='+self.address)
        for phase in ['PENDING_DEPOSIT','SUCCESS','INCOMPLETE_DEPOSIT']:
            status['status']=phase
            report=self.audit(self.wallet)
            self.assertFalse(report['confirmedRefund'])
            self.assertEqual(report['checks']['received']['state'],'unknown')

    def test_dry_quote_uses_only_signed_deadline(self):
        self.quote['quoteRequest']['dry'] = True
        now = datetime.fromisoformat(self.quote['quoteRequest']['deadline'].replace('Z', '+00:00'))
        report = live.preflight(self.quote, lambda _: None, now=now)
        self.assertTrue(report['expired'])
        self.assertIsNone(report['depositAddress'])

    def test_signature_prefix_is_required(self):
        self.quote['signature'] = self.quote['signature'].split(':', 1)[1]
        with self.assertRaisesRegex(ValueError, 'подпись'):
            signed(self.quote)

    def test_native_wallet_record(self):
        receipt = {'txid':self.wallet['observedTxid'],'blockhash':self.wallet['blockhash'],'confirmations':2,
            'details':[{'category':'receive','address':self.wallet['address'],'amount':'0.004','vout':self.wallet['vout']}]}
        self.assertEqual(self.audit(receipt)['exitCode'], 0)
        receipt['details'][0]['involvesWatchonly'] = True
        self.assertEqual(self.audit(receipt)['exitCode'], 1)
        receipt['details'][0]['involvesWatchonly'] = False
        receipt['details'][0]['spendable'] = False
        self.assertEqual(self.audit(receipt)['exitCode'], 1)
        del receipt['details'][0]['spendable']
        receipt['details'][0]['amount']='0.00399999'
        self.assertEqual(self.audit(receipt)['exitCode'], 1)
