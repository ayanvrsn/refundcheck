"""Check provider evidence, verdict precedence, and bilingual messages."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from probes import refund_privacy as privacy


TRANSPARENT = "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x"
EVIDENCE = "evidence/tidepool/quote.json"


def capability(level="unknown"):
    return {"level": level, "evidence": [] if level == "unknown" else [EVIDENCE], "note": ""}


class RefundPrivacyTests(unittest.TestCase):
    def setUp(self):
        os.environ["REFUNDCHECK_OFFLINE"] = "1"
        self.addresses = json.loads((ROOT / "examples/fixtures/addresses.json").read_text())["addresses"]
        self.provider = {
            "label": {"ru": "Тестовый провайдер", "en": "Test provider"},
            "network": "test",
            "signedQuotes": False,
            "refundOutputs": {pool: capability() for pool in ("transparent", "sapling", "orchard")},
            "quoteAccepts": {kind: capability() for kind in ("transparent", "tex", "sapling", "unified")},
            "uaReceiverSelection": {"value": "unknown", **capability()},
            "scopeNote": {"ru": "Тест", "en": "Test"},
        }
        self.providers = {"test": self.provider}

    def check_rule(self, address, verdict, code, pools=()):
        report = privacy.verdict(self.addresses.get(address, address), "test", self.providers)
        self.assertEqual(report["canPromisePrivateRefund"], verdict)
        self.assertEqual(report["code"], code)
        basis = []
        for pool in pools:
            record = (self.provider["quoteAccepts"][pool.removeprefix("quote:")]
                      if pool.startswith("quote:") else self.provider["refundOutputs"][pool])
            basis.append({"pool": pool, "level": record["level"], "evidence": record["evidence"]})
        self.assertEqual(report["basis"], basis)
        self.assertIs(report["finalAnswerAfterRefund"], verdict == "unknown")
        for field in ("userMessage", "developerHint"):
            self.assertEqual(set(report[field]), {"ru", "en"})
            for message in report[field].values():
                self.assertTrue(message)
                self.assertNotRegex(message, r"[{}]")
        return report

    def test_providers_json_valid(self):
        providers = privacy.load_providers(ROOT / "providers.json")
        self.assertEqual(set(providers), {"tidepool-testnet", "maya-regtest", "maya-mainnet"})

    def test_providers_validator_rejects(self):
        document = {"url": "https://example.com", "quote": "Documented", "retrievedAt": "2026-12-10T00:00:00Z"}
        cases = (
            ("schema", (), "schema", "incorrect"),
            ("missing", ("test", "refundOutputs"), "sapling", None),
            ("network", ("test",), "network", "invalid"),
            ("level", ("test", "refundOutputs", "sapling"), "level", "invalid"),
            ("own run", ("test", "refundOutputs", "sapling"), "level", "verified-own-run"),
            ("observed", ("test", "refundOutputs", "sapling"), "level", "observed-public-record"),
            ("documented", ("test", "refundOutputs", "sapling"), "level", "documented"),
            ("unsupported", ("test", "refundOutputs", "sapling"), "level", "unsupported"),
            ("path escape", ("test", "refundOutputs", "sapling"), "evidence", ["../../README.md"]),
            ("absolute path", ("test", "refundOutputs", "sapling"), "evidence", [str(ROOT / EVIDENCE)]),
            ("bad url", ("test", "refundOutputs", "sapling"), "evidence", [{**document, "url": "http://example.com"}]),
            ("bad date", ("test", "refundOutputs", "sapling"), "evidence", [{**document, "retrievedAt": "later"}]),
            ("selector", ("test", "uaReceiverSelection"), "value", "shielded-preferred"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "providers.json"
            for name, keys, field, value in cases:
                with self.subTest(name=name):
                    registry = {"schema": "refundcheck/providers/v1", "providers": deepcopy(self.providers)}
                    parent = registry["providers"] if keys else registry
                    for key in keys:
                        parent = parent[key]
                    if value is None:
                        del parent[field]
                    else:
                        parent[field] = value
                    path.write_text(json.dumps(registry))
                    with self.assertRaises(ValueError):
                        privacy.load_providers(path)

    def test_rule_01_unsupported_address(self):
        self.check_rule("garbage", "unknown", "UNSUPPORTED_ADDRESS")

    def test_rule_02_network_mismatch(self):
        self.check_rule("t-main-p2pkh", "risk", "NETWORK_MISMATCH")

    def test_rule_03_sprout_address(self):
        self.check_rule("sprout-test", "risk", "SPROUT_ADDRESS")

    def test_rule_04_provider_rejects_address(self):
        self.provider["quoteAccepts"]["unified"] = capability("unsupported")
        self.check_rule("ua-test-s-o", "no", "PROVIDER_REJECTS_ADDRESS", ("quote:unified",))

    def test_rule_05_transparent_address(self):
        self.check_rule(TRANSPARENT, "no", "TRANSPARENT_ADDRESS", ("transparent",))

    def test_rule_06_tex_address(self):
        self.check_rule("tex-test", "no", "TEX_ADDRESS", ("transparent",))

    def test_rule_07_unsupported_ua_metadata(self):
        # Revision 0 rejects this metadata during parsing. Test the decision rule with a decoded address.
        info = privacy.classify(self.addresses["ua-test-s-o"])
        info["mustUnderstandTypecodes"] = [0xE0]
        with patch.object(privacy, "classify", return_value=info):
            self.check_rule("ua-test-mu", "unknown", "UNSUPPORTED_UA_METADATA")

    def test_rule_08_ua_transparent_only(self):
        # A current ZIP-316 UA cannot have only transparent receivers. Test the decision table directly.
        info = {**privacy.classify(TRANSPARENT), "kind": "unified"}
        with patch.object(privacy, "classify", return_value=info):
            self.check_rule(TRANSPARENT, "no", "UA_TRANSPARENT_ONLY", ("transparent",))

    def test_rule_09_unsupported_address(self):
        info = {**privacy.classify(TRANSPARENT), "kind": "unified", "hasTransparent": False,
                "hasUnknownReceivers": True, "receivers": [{"type": "unknown", "typecode": 5}]}
        with patch.object(privacy, "classify", return_value=info):
            self.check_rule(TRANSPARENT, "unknown", "UNSUPPORTED_ADDRESS")

    def test_rule_10_shielded_supported(self):
        self.provider["quoteAccepts"]["sapling"] = capability("documented")
        self.provider["refundOutputs"]["sapling"] = capability("verified-own-run")
        self.check_rule("sapling-test", "yes", "SHIELDED_SUPPORTED", ("sapling",))

    def test_rule_11_provider_cannot_send_shielded(self):
        self.provider["quoteAccepts"]["sapling"] = capability("documented")
        self.provider["refundOutputs"]["sapling"] = capability("unsupported")
        self.check_rule("sapling-test", "risk", "PROVIDER_CANNOT_SEND_SHIELDED", ("sapling",))

    def test_rule_12_provider_capability_unknown(self):
        self.check_rule("ua-test-s-o", "unknown", "PROVIDER_CAPABILITY_UNKNOWN", ("quote:unified", "orchard", "sapling"))

    def test_rule_13_ua_transparent_fallback(self):
        self.provider["refundOutputs"].update(sapling=capability("unsupported"), orchard=capability("unsupported"))
        self.check_rule("ua-test-t-s-o", "no", "UA_TRANSPARENT_FALLBACK", ("orchard", "sapling", "transparent"))

    def test_rule_14_shielded_supported(self):
        self.provider["quoteAccepts"]["unified"] = capability("documented")
        self.provider["refundOutputs"]["sapling"] = capability("observed-public-record")
        self.provider["uaReceiverSelection"] = {"value": "shielded-preferred", **capability("verified-own-run")}
        self.check_rule("ua-test-t-s-o", "unknown", "UA_RECEIVER_CHOICE_UNKNOWN",
                        ("orchard", "sapling", "transparent"))
        self.provider["refundOutputs"]["orchard"] = capability("documented")
        self.check_rule("ua-test-t-s-o", "yes", "SHIELDED_SUPPORTED", ("orchard", "sapling", "transparent"))

    def test_rule_15_ua_receiver_choice_unknown(self):
        self.provider["refundOutputs"]["sapling"] = capability("verified-own-run")
        self.check_rule("ua-test-t-s-o", "unknown", "UA_RECEIVER_CHOICE_UNKNOWN",
                        ("orchard", "sapling", "transparent"))

    def test_unverified_unified_support_does_not_pass(self):
        registry = privacy.load_providers(ROOT / "providers.json")
        from probes.zcash_addr import _bech32_decode, _decode_unified, encode_unified

        hrp, payload, _ = _bech32_decode(self.addresses["ua-test-s-o"])
        address = encode_unified(_decode_unified(hrp, payload).items(), "u")
        report = privacy.verdict(address, "maya-mainnet", registry)
        self.assertEqual(report["canPromisePrivateRefund"], "unknown")

    def test_receiver_selection_does_not_hide_unknown_receivers(self):
        self.provider["quoteAccepts"]["unified"] = capability("documented")
        self.provider["refundOutputs"]["sapling"] = capability("observed-public-record")
        self.provider["uaReceiverSelection"] = {"value": "shielded-preferred", **capability("documented")}
        info = privacy.classify(self.addresses["ua-test-s-o"])
        info["hasUnknownReceivers"] = True
        with patch.object(privacy, "classify", return_value=info):
            self.check_rule("ua-test-s-o", "unknown", "UA_RECEIVER_CHOICE_UNKNOWN", ("orchard", "sapling"))

    def test_documented_transparent_preference(self):
        self.provider["quoteAccepts"]["unified"] = capability("documented")
        self.provider["refundOutputs"]["sapling"] = capability("verified-own-run")
        self.provider["uaReceiverSelection"] = {"value": "transparent-preferred", **capability("documented")}
        self.check_rule("ua-test-t-s-o", "no", "UA_TRANSPARENT_FALLBACK", ("orchard", "sapling", "transparent"))

    def test_rule_order(self):
        self.provider["quoteAccepts"]["transparent"] = capability("unsupported")
        self.check_rule("t-main-p2pkh", "risk", "NETWORK_MISMATCH")

    def test_messages_complete(self):
        self.assertEqual(len(privacy._MESSAGES), 13)
        for code, messages in privacy._MESSAGES.items():
            with self.subTest(code=code):
                self.assertEqual(set(messages), {"ru", "en"})
                self.assertTrue(all(messages.values()))

    def test_messages_exact(self):
        providers = privacy.load_providers(ROOT / "providers.json")
        report = privacy.verdict(TRANSPARENT, "tidepool-testnet", providers)
        self.assertEqual(report["userMessage"]["ru"],
                         "В этом заказе Tidepool Testnet указан прозрачный адрес возврата. "
                         "Если произойдёт возврат, адрес и сумма выхода будут видны в блокчейне.")

    def test_format_amount(self):
        for amount, network, lang, expected in (
            (400000, "test", "ru", "0,004"), (400000, "test", "en", "0.004"),
            (40305000, "regtest", "ru", "0,40305"), (100000000, "main", "ru", "1"),
        ):
            with self.subTest(amount=amount, network=network, lang=lang):
                self.assertEqual(privacy.format_amount(amount, network, lang), expected)

    def test_outcome_messages(self):
        for state, ru, en in (
            ("pass", "Кошелёк подтвердил получение.", "The wallet confirmed receipt."),
            ("unknown", "Получение кошельком не подтверждено.", "Wallet receipt is not confirmed."),
            ("fail", "Запись кошелька не совпала с возвратом.", "The wallet record does not match the refund."),
        ):
            with self.subTest(state=state):
                self.assertEqual(privacy.outcome_message(400000, "test", state), {
                    "ru": f"Вернулись 0,004 TAZ. {ru} В блокчейне видны адрес и сумма выхода.",
                    "en": f"0.004 TAZ was refunded. {en} The output address and amount are visible on-chain.",
                })

    def test_yes_never_from_address_alone(self):
        for fixture, address in self.addresses.items():
            with self.subTest(fixture=fixture):
                self.provider["network"] = privacy.classify(address)["network"] or "test"
                result = privacy.verdict(address, "test", self.providers)
                self.assertNotEqual(result["canPromisePrivateRefund"], "yes")


if __name__ == "__main__":
    unittest.main()
