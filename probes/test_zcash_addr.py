import json
import os
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from probes import make_fixtures, zcash_addr


def _vectors(name):
    return json.loads((ROOT / "probes" / "vectors" / name).read_bytes())[2:]


def _vector_items(row):
    items = {
        code: bytes.fromhex(encoded)
        for code, encoded in enumerate(row[:4])
        if encoded is not None
    }
    unknown_code, unknown_bytes = row[4:6]
    if unknown_code is not None:
        items[unknown_code] = bytes.fromhex(unknown_bytes)
    return items


class ZcashAddressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads((ROOT / "examples/fixtures/addresses.json").read_bytes())["addresses"]

    def setUp(self):
        os.environ["REFUNDCHECK_OFFLINE"] = "1"

    def test_f4jumble_vectors(self):
        for index, (normal, jumbled) in enumerate(_vectors("f4jumble.json")):
            with self.subTest(index=index):
                normal, jumbled = bytes.fromhex(normal), bytes.fromhex(jumbled)
                self.assertEqual(zcash_addr.f4jumble(normal), jumbled)
                self.assertEqual(zcash_addr.f4jumble_inv(jumbled), normal)

    def test_f4jumble_length_bounds(self):
        for transform in (zcash_addr.f4jumble, zcash_addr.f4jumble_inv):
            for length in (47, 4194369):
                with self.subTest(transform=transform.__name__, length=length):
                    with self.assertRaises(ValueError):
                        transform(bytes(length))
        self.assertEqual(zcash_addr.f4jumble_inv(zcash_addr.f4jumble(bytes(48))), bytes(48))

    def test_ua_vectors_decode(self):
        for index, row in enumerate(_vectors("unified_address.json")):
            with self.subTest(index=index):
                result = zcash_addr.classify(row[6])
                self.assertTrue(result["valid"], result["error"])
                self.assertEqual((result["kind"], result["network"]), ("unified", "main"))
                hrp, payload, _ = zcash_addr._bech32_decode(row[6])
                self.assertEqual(zcash_addr._decode_unified(hrp, payload), _vector_items(row))
                if row[4] is not None:
                    self.assertIn({"type": "unknown", "typecode": row[4]}, result["receivers"])
                    self.assertTrue(result["hasUnknownReceivers"])

    def test_ua_vectors_encode(self):
        for index, row in enumerate(_vectors("unified_address.json")):
            with self.subTest(index=index):
                items = list(_vector_items(row).items())
                self.assertEqual(zcash_addr.encode_unified(items, "u"), row[6])

    def test_fixtures_deterministic(self):
        on_disk = (ROOT / "examples/fixtures/addresses.json").read_bytes()
        self.assertEqual(make_fixtures._fixtures_bytes(), on_disk)
        self.assertEqual(make_fixtures._fixtures_bytes(), on_disk)

    def test_ua_fixture_kinds(self):
        expected = {
            "ua-main-t-s-o": ("main", [0, 2, 3]),
            "ua-test-t-s-o": ("test", [0, 2, 3]),
            "ua-test-s-o": ("test", [2, 3]),
            "ua-test-o": ("test", [3]),
            "ua-regtest-s": ("regtest", [2]),
        }
        self.assertEqual(
            {name for name in self.fixtures if name.startswith("ua-")},
            set(expected) | {"ua-test-t-only", "ua-test-mu"},
        )
        for name, (network, codes) in expected.items():
            with self.subTest(name=name):
                result = zcash_addr.classify(self.fixtures[name])
                self.assertTrue(result["valid"], result["error"])
                self.assertEqual(result["kind"], "unified")
                self.assertEqual(result["network"], network)
                receivers = [
                    {"type": {0: "p2pkh", 2: "sapling", 3: "orchard"}[code], "typecode": code}
                    for code in codes
                ]
                self.assertEqual(result["receivers"], receivers)
                self.assertEqual(result["hasTransparent"], 0 in codes)
                self.assertEqual(result["shieldedTypes"], sorted(
                    item["type"] for item in receivers if item["typecode"] in (2, 3)
                ))
                self.assertEqual(result["mustUnderstandTypecodes"], [])

        for name in ("ua-test-t-only", "ua-test-mu"):
            with self.subTest(name=name):
                result = zcash_addr.classify(self.fixtures[name])
                self.assertFalse(result["valid"])
                self.assertEqual(result["kind"], "unknown")
                self.assertEqual(result["receivers"], [])
                self.assertEqual(result["mustUnderstandTypecodes"], [])

    def _ua_words(self, body, *, hrp="utest", padding_hrp=None):
        padding = (padding_hrp or hrp).encode("ascii").ljust(16, b"\0")
        return zcash_addr._bech32_encode(hrp, zcash_addr.f4jumble(body + padding), zcash_addr._BECH32M)

    def _test_sapling_item(self):
        _, raw, _ = zcash_addr._bech32_decode(self.fixtures["sapling-test"])
        return b"\x02\x2b" + raw

    def test_ua_bad_checksum(self):
        address = self.fixtures["ua-test-t-s-o"]
        separator = address.index("1")
        bad_char = "q" if address[separator + 1] != "q" else "p"
        bad = address[:separator + 1] + bad_char + address[separator + 2:]
        self.assertFalse(zcash_addr.classify(bad)["valid"])

    def test_ua_bech32_not_m(self):
        hrp, payload, _ = zcash_addr._bech32_decode(self.fixtures["ua-test-t-s-o"])
        bad = zcash_addr._bech32_encode(hrp, payload, zcash_addr._BECH32)
        self.assertFalse(zcash_addr.classify(bad)["valid"])

    def test_ua_mixed_case(self):
        address = self.fixtures["ua-test-t-s-o"]
        result = zcash_addr.classify(address[0].upper() + address[1:])
        self.assertFalse(result["valid"])
        self.assertEqual(result["error"], "mixed case")

    def test_ua_uppercase_ok(self):
        address = self.fixtures["ua-test-t-s-o"]
        upper = zcash_addr.classify(address.upper())
        lower = zcash_addr.classify(address)
        self.assertTrue(upper["valid"])
        self.assertEqual(upper.pop("input"), address.upper()[:120])
        lower.pop("input")
        self.assertEqual(upper, lower)

    def test_ua_bad_padding(self):
        address = self._ua_words(self._test_sapling_item(), padding_hrp="u")
        self.assertEqual(zcash_addr.classify(address)["error"], "bad padding")

    def test_ua_unsorted_items(self):
        body = self._test_sapling_item() + b"\x00\x14" + bytes(20)
        self.assertEqual(zcash_addr.classify(self._ua_words(body))["error"], "items not sorted")

    def test_ua_duplicate_typecode(self):
        self.assertFalse(zcash_addr.classify(self._ua_words(self._test_sapling_item() * 2))["valid"])

    def test_ua_p2pkh_and_p2sh(self):
        body = b"\x00\x14" + bytes(20) + b"\x01\x14" + bytes(20) + self._test_sapling_item()
        self.assertFalse(zcash_addr.classify(self._ua_words(body))["valid"])

    def test_ua_wrong_receiver_length(self):
        body = b"\x02\x2a" + self._test_sapling_item()[2:44]
        self.assertFalse(zcash_addr.classify(self._ua_words(body))["valid"])

    def test_ua_reserved_typecode(self):
        sapling = self._test_sapling_item()
        body = sapling + b"\xfd\xfd\x00\x05" + bytes(5)
        result = zcash_addr.classify(self._ua_words(body))
        self.assertTrue(result["valid"], result["error"])
        self.assertTrue(result["hasUnknownReceivers"])
        self.assertIn({"type": "unknown", "typecode": 0xFD}, result["receivers"])
        out_of_range = sapling + b"\xfe\x01\x00\x00\x02\x00"
        self.assertFalse(zcash_addr.classify(self._ua_words(out_of_range))["valid"])

    def test_ua_noncanonical_compactsize(self):
        body = self._test_sapling_item() + b"\x04\xfd\x05\x00" + bytes(5)
        self.assertFalse(zcash_addr.classify(self._ua_words(body))["valid"])

    def test_ua_unsupported_hrp(self):
        self.assertEqual(
            zcash_addr.classify(self._ua_words(self._test_sapling_item(), hrp="ur"))["error"],
            "unsupported hrp",
        )

    def test_transparent_known(self):
        result = zcash_addr.classify("tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x")
        self.assertTrue(result["valid"], result["error"])
        self.assertEqual((result["kind"], result["network"]), ("transparent", "test"))
        self.assertEqual(result["receivers"], [{"type": "p2pkh", "typecode": 0}])
        self.assertEqual(result["alsoValidOn"], ["regtest"])

    def test_transparent_all_prefixes(self):
        expected = {
            "t-main-p2pkh": ("main", "p2pkh", 0),
            "t-test-p2pkh": ("test", "p2pkh", 0),
            "t-test-p2sh": ("test", "p2sh", 1),
        }
        main_p2sh = zcash_addr.encode_transparent("p2sh", bytes(20), "main")
        inputs = {**self.fixtures, "t-main-p2sh": main_p2sh}
        expected["t-main-p2sh"] = ("main", "p2sh", 1)
        for name, (network, receiver_type, code) in expected.items():
            with self.subTest(name=name):
                result = zcash_addr.classify(inputs[name])
                self.assertTrue(result["valid"], result["error"])
                self.assertEqual((result["kind"], result["network"]), ("transparent", network))
                self.assertEqual(result["receivers"], [{"type": receiver_type, "typecode": code}])

    def test_transparent_bad_checksum(self):
        address = self.fixtures["t-test-p2pkh"]
        bad = address[:-1] + ("1" if address[-1] != "1" else "2")
        result = zcash_addr.classify(bad)
        self.assertFalse(result["valid"])
        self.assertEqual(result["error"], "bad checksum")

    def test_sapling_all_networks(self):
        order = json.loads((ROOT / "evidence/maya/order.json").read_bytes())
        addresses = [(self.fixtures[f"sapling-{network}"], network) for network in ("main", "test", "regtest")]
        addresses.append((order["destination"], "regtest"))
        for address, network in addresses:
            with self.subTest(address=address):
                result = zcash_addr.classify(address)
                self.assertTrue(result["valid"], result["error"])
                self.assertEqual((result["kind"], result["network"]), ("sapling", network))
                self.assertEqual(result["shieldedTypes"], ["sapling"])

    def test_sapling_wrong_length(self):
        address = zcash_addr._bech32_encode("zs", bytes(42), zcash_addr._BECH32)
        self.assertFalse(zcash_addr.classify(address)["valid"])

    def test_tex(self):
        addresses = {
            "test": self.fixtures["tex-test"],
            "main": "tex1s2rt77ggv6q989lr49rkgzmh5slsksa9khdgte",
        }
        for network, address in addresses.items():
            with self.subTest(network=network):
                result = zcash_addr.classify(address)
                self.assertTrue(result["valid"], result["error"])
                self.assertEqual((result["kind"], result["network"]), ("tex", network))
                self.assertTrue(result["hasTransparent"])
                self.assertFalse(result["hasShielded"])
        regtest = zcash_addr._bech32_encode("texregtest", bytes(20), zcash_addr._BECH32M)
        self.assertEqual(zcash_addr.classify(regtest)["error"], "unsupported hrp")

    def test_sprout(self):
        result = zcash_addr.classify(self.fixtures["sprout-test"])
        self.assertTrue(result["valid"], result["error"])
        self.assertEqual((result["kind"], result["network"]), ("sprout", "test"))
        self.assertEqual(result["receivers"], [])
        self.assertEqual(result["alsoValidOn"], ["regtest"])

    def test_garbage_never_raises(self):
        garbage = [None, 123, "", " " + self.fixtures["t-test-p2pkh"], "https://example.com",
                   "utest1-unclassified", "z" * 5000]
        random_source = random.Random(316)
        alphabet = zcash_addr._BASE58 + zcash_addr._BECH32_ALPHABET + "-?! 🐍\x00"
        garbage.extend(
            "".join(random_source.choices(alphabet, k=random_source.randint(0, 200)))
            for _ in range(2000)
        )
        for address in garbage:
            with self.subTest(address=address):
                self.assertFalse(zcash_addr.classify(address)["valid"])
