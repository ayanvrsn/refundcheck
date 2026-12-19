import json
from pathlib import Path
import unittest

from refund_check import replay_maya
from release_gate.refundcheck_release_gate import verdict

ROOT = Path(__file__).resolve().parents[1]

class RecordedMayaPolicyPair(unittest.TestCase):
    def test_real_replay_matches_redacted_regression_baseline(self):
        evidence = ROOT / 'evidence'
        soft = replay_maya(evidence, {'requireProviderPrivate': False, 'adjustReceipt': False})
        strict = replay_maya(evidence, {'requireProviderPrivate': True, 'adjustReceipt': False})
        self.assertEqual(soft['refundTxid'], strict['refundTxid'])
        self.assertEqual(soft['zats'], strict['zats'])
        self.assertEqual(
            {key: value for key, value in soft.items() if key not in ('requireProviderPrivate', 'passed')},
            {key: value for key, value in strict.items() if key not in ('requireProviderPrivate', 'passed')},
        )
        self.assertIs(soft['passed'], True)
        self.assertIs(strict['passed'], False)
        self.assertIs(strict['received'], True)
        self.assertIs(strict['shielded'], True)
        self.assertIs(strict['providerPrivate'], False)
        decision = {
            'schema': 'refundcheck.replay-decision.v1',
            'source': 'recorded-regtest',
            'receiptConfirmed': strict['received'],
            'shieldedOutput': strict['shielded'],
            'providerConfidentiality': strict['providerPrivate'],
            'requireProviderPrivacy': strict['requireProviderPrivate'],
            'selectedPolicyPassed': strict['passed'],
            'walletAction': 'review-before-promising' if all(
                strict[key] is True for key in ('received', 'shielded', 'providerPrivate')
            ) else 'do-not-promise-private-refund',
        }
        expected = json.loads((ROOT / 'release_gate' / 'recorded-regtest.json').read_text(encoding='utf-8'))
        self.assertEqual(decision, expected)
        self.assertEqual(verdict(decision), 'hold')
