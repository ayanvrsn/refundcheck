"""Verify the signed and parameters-only refund preflight paths."""

from datetime import datetime
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from probes import tidepool_live as live
from refund_check import signed


TRANSPARENT = "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x"


class PreflightPrivacyTests(unittest.TestCase):
    def setUp(self):
        os.environ["REFUNDCHECK_OFFLINE"] = "1"
        self.quote = json.loads((ROOT / "examples/new-unfunded-quote.json").read_text())
        self.fixtures = json.loads((ROOT / "examples/fixtures/addresses.json").read_text())["addresses"]
        self.maya = json.loads((ROOT / "evidence/maya/order.json").read_text())["destination"]

    def test_signed_quote(self):
        now = datetime.fromisoformat(self.quote["timestamp"].replace("Z", "+00:00"))
        report = live.preflight(self.quote, signed, ["shielded"], now=now)
        self.assertEqual(report["refundPrivacy"]["code"], "TRANSPARENT_ADDRESS")
        self.assertEqual(report["exitCode"], 1)
        self.assertEqual(report["checks"]["shielded"]["message"], report["refundPrivacy"]["userMessage"]["ru"])
        self.assertTrue(report["signatureVerified"])

    def test_preflight_parameters(self):
        for provider, address, exit_code, verdict, code in (
            ("tidepool-testnet", TRANSPARENT, 1, "no", "TRANSPARENT_ADDRESS"),
            ("maya-regtest", self.maya, 0, "yes", "SHIELDED_SUPPORTED"),
            ("maya-regtest", TRANSPARENT, 1, "no", "TRANSPARENT_ADDRESS"),
            ("maya-mainnet", self.maya, 1, "risk", "NETWORK_MISMATCH"),
            ("tidepool-testnet", "ua-test-t-s-o", 1, "no", "PROVIDER_REJECTS_ADDRESS"),
            ("tidepool-testnet", "ua-test-s-o", 1, "no", "PROVIDER_REJECTS_ADDRESS"),
            ("maya-mainnet", "ua-main-t-s-o", 2, "unknown", "UA_RECEIVER_CHOICE_UNKNOWN"),
            ("tidepool-testnet", "tex-test", 1, "no", "PROVIDER_REJECTS_ADDRESS"),
            ("tidepool-testnet", "sapling-test", 1, "no", "PROVIDER_REJECTS_ADDRESS"),
            ("tidepool-testnet", "sprout-test", 1, "risk", "SPROUT_ADDRESS"),
            ("tidepool-testnet", "ua-test-mu", 2, "unknown", "UNSUPPORTED_ADDRESS"),
            ("tidepool-testnet", "garbage", 2, "unknown", "UNSUPPORTED_ADDRESS"),
        ):
            with self.subTest(provider=provider, address=address):
                report = live.preflight_parameters(self.fixtures.get(address, address), provider, ["shielded"])
                self.assertEqual(report["exitCode"], exit_code)
                self.assertEqual(report["refundPrivacy"]["canPromisePrivateRefund"], verdict)
                self.assertEqual(report["refundPrivacy"]["code"], code)
                self.assertEqual(report["source"], "parameters")
                self.assertFalse(report["signatureVerified"])

    def test_signed_quote_rejects_other_provider(self):
        with self.assertRaisesRegex(ValueError, "Подписанные котировки"):
            live.preflight(self.quote, signed, provider="maya-regtest")

    def test_promise_is_an_audit_requirement(self):
        with self.assertRaisesRegex(ValueError, "--require promise применяется к audit\\."):
            live.preflight(self.quote, signed, ["promise"])
        with self.assertRaisesRegex(ValueError, "--require promise применяется к audit\\."):
            live.preflight_parameters(TRANSPARENT, "tidepool-testnet", ["promise"])

    def test_transparent_testnet_only(self):
        self.assertFalse(live.transparent(self.fixtures["t-main-p2pkh"]))
        self.assertTrue(live.transparent(TRANSPARENT))

    def test_no_fetch_in_offline_mode(self):
        with self.assertRaisesRegex(ValueError, "Сетевые запросы отключены"):
            live.fetch("https://example.com")


if __name__ == "__main__":
    unittest.main()
