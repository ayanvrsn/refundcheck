"""Build deterministic address fixtures from public Zcash test vectors."""

import hashlib
import json
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[1]
_VECTORS = Path("probes/vectors/unified_address.json")
_OUTPUT = Path("examples/fixtures/addresses.json")

if not __package__:
    sys.path.insert(0, str(_ROOT))
    __package__ = "probes"

from .zcash_addr import (
    _base58check_encode,
    encode_sapling,
    encode_tex,
    encode_transparent,
    encode_unified,
)


def generate_fixtures():
    vector_bytes = (_ROOT / _VECTORS).read_bytes()
    rows = json.loads(vector_bytes)[2:]
    provenance = {
        "vectorsFile": _VECTORS.as_posix(),
        "vectorsSha256": hashlib.sha256(vector_bytes).hexdigest(),
    }
    for index, row in enumerate(rows):
        if row[0] and row[2] and row[3]:
            transparent, sapling, orchard = (bytes.fromhex(row[i]) for i in (0, 2, 3))
            break
    else:
        index, row = next((i, row) for i, row in enumerate(rows) if row[2] and row[3])
        transparent_index, transparent_row = next(
            (i, row) for i, row in enumerate(rows) if row[0]
        )
        sapling, orchard = bytes.fromhex(row[2]), bytes.fromhex(row[3])
        transparent = bytes.fromhex(transparent_row[0])
        provenance["transparentVectorIndex"] = transparent_index
    provenance["vectorIndex"] = index

    t, s, o = (0, transparent), (2, sapling), (3, orchard)
    addresses = {
        "ua-main-t-s-o": encode_unified([t, s, o], "u"),
        "ua-test-t-s-o": encode_unified([t, s, o], "utest"),
        "ua-test-s-o": encode_unified([s, o], "utest"),
        "ua-test-o": encode_unified([o], "utest"),
        "ua-test-t-only": encode_unified([t], "utest"),
        "ua-test-mu": encode_unified([s, (0xE0, bytes(4))], "utest"),
        "ua-regtest-s": encode_unified([s], "uregtest"),
        "sapling-main": encode_sapling(sapling, "main"),
        "sapling-test": encode_sapling(sapling, "test"),
        "sapling-regtest": encode_sapling(sapling, "regtest"),
        "t-main-p2pkh": encode_transparent("p2pkh", transparent, "main"),
        "t-test-p2pkh": encode_transparent("p2pkh", transparent, "test"),
        "t-test-p2sh": encode_transparent("p2sh", transparent, "test"),
        "tex-test": encode_tex(transparent, "test"),
        "sprout-test": _base58check_encode(b"\x16\xb6" + bytes(64)),
    }
    return {
        "schema": "refundcheck/address-fixtures/v1",
        "warning": (
            "Synthetic addresses derived from PUBLIC Zcash test vectors. Anyone can spend funds "
            "sent here. NEVER fund. Use only for tests and dry quotes."
        ),
        "provenance": provenance,
        "addresses": addresses,
    }


def _fixtures_bytes():
    return (json.dumps(generate_fixtures(), indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


if __name__ == "__main__":
    output = _ROOT / _OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(_fixtures_bytes())
