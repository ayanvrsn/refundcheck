import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from probes import zcash_addr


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
