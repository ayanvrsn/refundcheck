"""Regression checks against the sprint's recorded order, not generated transfers."""
import copy
import json
from pathlib import Path
import unittest

from tidepool_gate import check, EvidenceError

CASE = Path(__file__).resolve().parents[1] / "evidence" / "tidepool"


def capture(name):
    return json.loads((CASE / (name + ".json")).read_text())


class RefundBindingTests(unittest.TestCase):
    def setUp(self):
        self.inputs = [capture(name) for name in ("quote", "status", "observer-deposit", "observer-refund", "wallet-receipt")]

    def test_real_refund(self):
        verdict = check(*self.inputs)
        self.assertTrue(verdict["recipient_confirmed"])
        self.assertEqual(verdict["refund_zat"], 400000)

    def test_deposit_cannot_replace_outbound(self):
        self.inputs[3] = self.inputs[2]
        with self.assertRaisesRegex(EvidenceError, "not the provider's refund"):
            check(*self.inputs)

    def test_treasury_sweep_is_not_a_refund(self):
        self.inputs[3] = capture("observer-sweep")
        with self.assertRaisesRegex(EvidenceError, "not the provider's refund"):
            check(*self.inputs)

    def test_wallet_observer_disagreement(self):
        self.inputs[4]["blockhash"] = "0" * 64
        with self.assertRaisesRegex(EvidenceError, "disagree on block"):
            check(*self.inputs)

    def test_requires_wallet_block_reference(self):
        for field in ("blockhash", "blockheight"):
            with self.subTest(field=field):
                args = copy.deepcopy(self.inputs)
                del args[4][field]
                with self.assertRaisesRegex(EvidenceError, "Wallet and observer disagree"):
                    check(*args)

    def test_requires_provider_transaction_links(self):
        for field in ("originChainTxHashes", "destinationChainTxHashes"):
            with self.subTest(field=field):
                args = copy.deepcopy(self.inputs)
                args[1]["swapDetails"][field] = []
                with self.assertRaisesRegex(EvidenceError, "Provider did not link"):
                    check(*args)

    def test_wrong_amount_by_one_zatoshi(self):
        self.inputs[4]["amountZat"] += 1
        with self.assertRaisesRegex(EvidenceError, "exact amount"):
            check(*self.inputs)

    def test_provider_and_chain_do_not_substitute_for_wallet(self):
        self.inputs[4] = None
        with self.assertRaisesRegex(EvidenceError, "wallet receipt is missing"):
            check(*self.inputs)

    def test_another_order(self):
        self.inputs[1]["correlationId"] += "-other"
        with self.assertRaisesRegex(EvidenceError, "Order and provider status differ"):
            check(*self.inputs)

    def test_orphan_or_no_confirmations(self):
        for key, value in (("isCanonical", False), ("confirmations", 0)):
            with self.subTest(key=key):
                args = copy.deepcopy(self.inputs)
                args[3][key] = value
                with self.assertRaisesRegex(EvidenceError, "Observer did not confirm"):
                    check(*args)

    def test_unrelated_confirmed_output_is_not_a_receipt(self):
        self.inputs[4]["vout"] = self.inputs[4]["vout"] + 1
        with self.assertRaisesRegex(EvidenceError, "outpoint"):
            check(*self.inputs)

    def test_mismatched_public_amount_does_not_pass(self):
        receipt = self.inputs[4]
        output = next(o for o in self.inputs[3]["outputs"] if o["vout_index"] == receipt["vout"])
        output["value"] = str(receipt["amountZat"] - 1)
        with self.assertRaisesRegex(EvidenceError, "Observer output"):
            check(*self.inputs)

    def test_provider_must_label_native_outbound(self):
        self.inputs[1]["tidepool"]["explorer"] = []
        with self.assertRaisesRegex(EvidenceError, "unique provider-labelled"):
            check(*self.inputs)


if __name__ == "__main__":
    unittest.main()
