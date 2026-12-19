import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DEMO = json.loads((ROOT / 'recorded-regtest.json').read_text())

class GateTests(unittest.TestCase):
    def run_cli(self, data, *args):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'decision.json'
            path.write_text(data if isinstance(data, str) else json.dumps(data))
            return subprocess.run([sys.executable, str(ROOT / 'refundcheck_release_gate.py'),
                                   str(path), *args], capture_output=True, text=True)

    def test_recorded_hold_is_expected(self):
        r = self.run_cli(DEMO, '--expect', 'hold')
        self.assertEqual(r.returncode, 0)
        self.assertIn('REGRESSION PASS', r.stdout)

    def test_strict_readiness_rejects_recorded_hold(self):
        self.assertEqual(self.run_cli(DEMO).returncode, 1)

    def test_soft_pass_still_holds(self):
        data = dict(DEMO, requireProviderPrivacy=False, selectedPolicyPassed=True)
        self.assertEqual(self.run_cli(data, '--expect', 'hold').returncode, 0)

    def test_unknown_keeps_hold(self):
        data = dict(DEMO, providerConfidentiality=None)
        self.assertEqual(self.run_cli(data, '--expect', 'hold').returncode, 0)

    def test_synthetic_all_green_can_be_reviewed_not_promised(self):
        data = dict(DEMO, providerConfidentiality=True, selectedPolicyPassed=True,
                    walletAction='review-before-promising')
        self.assertEqual(self.run_cli(data).returncode, 0)
        self.assertEqual(self.run_cli(data, '--expect', 'hold').returncode, 1)

    def test_rejects_contradictory_wallet_action(self):
        self.assertEqual(self.run_cli(dict(DEMO, walletAction='review-before-promising')).returncode, 2)

    def test_rejects_extras_without_echo(self):
        r = self.run_cli(dict(DEMO, address='PRIVATE_EXAMPLE'))
        self.assertEqual(r.returncode, 2)
        self.assertNotIn('PRIVATE_EXAMPLE', r.stdout + r.stderr)

    def test_rejects_invalid_types_and_duplicate_keys(self):
        self.assertEqual(self.run_cli(dict(DEMO, shieldedOutput=1)).returncode, 2)
        self.assertEqual(self.run_cli('{"source": 1, "source": 2}').returncode, 2)
