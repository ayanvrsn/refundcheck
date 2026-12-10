import json
from pathlib import Path
import unittest
from maya_gate import check

CASE = Path(__file__).resolve().parents[1] / "evidence" / "maya"


class SaplingTests(unittest.TestCase):
    def setUp(self):
        read = lambda n: json.loads((CASE / (n + ".json")).read_text())
        self.status, self.order, self.wallet = (read(n) for n in ("maya-status", "order", "wallet-and-observer"))

    def verify(self):
        return check(self.status, self.order["inboundTxid"], self.order["destination"], self.wallet)

    def test_real_sapling_refund(self):
        self.assertEqual(self.verify()["received_zat"], 40305000)

    def test_deposit_instead_of_refund(self):
        self.wallet["refund_txid"] = self.order["inboundTxid"]
        with self.assertRaisesRegex(ValueError, "different transaction"):
            self.verify()

    def test_incorrect_amount(self):
        self.wallet["received_zat"] += 1
        with self.assertRaisesRegex(ValueError, "expected amount"):
            self.verify()

    def test_missing_wallet(self):
        self.wallet = None
        with self.assertRaisesRegex(ValueError, "No local Sapling receipt"):
            self.verify()

    def test_refund_receiver_must_be_in_swap_destination_field(self):
        request = self.status["tx"]
        parts = request["memo"].split(":")
        parts[2], parts[3] = parts[3], parts[2]
        request["memo"] = ":".join(parts)
        with self.assertRaisesRegex(ValueError, "refund address differs"):
            self.verify()

    def test_payment_without_refund_plan(self):
        self.status["planned_out_txs"][0]["refund"] = False
        with self.assertRaisesRegex(ValueError, "refund plan"):
            self.verify()
