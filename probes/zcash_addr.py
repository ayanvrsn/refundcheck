"""Classify Zcash addresses by their encoding and advertised receivers."""

import hashlib
import hmac


_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BECH32_ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32 = 1
_BECH32M = 0x2BC830A3
_BECH32_GENERATORS = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)

_UA_NETWORKS = {"u": "main", "utest": "test", "uregtest": "regtest"}
_SAPLING_NETWORKS = {"zs": "main", "ztestsapling": "test", "zregtestsapling": "regtest"}
_TEX_NETWORKS = {"tex": "main", "textest": "test"}
_TRANSPARENT_PREFIXES = {
    ("p2pkh", "main"): b"\x1c\xb8",
    ("p2sh", "main"): b"\x1c\xbd",
    ("p2pkh", "test"): b"\x1d\x25",
    ("p2sh", "test"): b"\x1c\xba",
}
_TRANSPARENT_TYPES = {prefix: entry for entry, prefix in _TRANSPARENT_PREFIXES.items()}
_SPROUT_NETWORKS = {b"\x16\x9a": "main", b"\x16\xb6": "test"}
_BASE58_PREFIXES = ("t1", "t3", "tm", "t2", "zc", "zt")
_RECEIVER_TYPES = {0: "p2pkh", 1: "p2sh", 2: "sapling", 3: "orchard"}
_RECEIVER_LENGTHS = {0: 20, 1: 20, 2: 43, 3: 43}
_COMPACT_SIZES = {0xFD: (2, 0xFD), 0xFE: (4, 0x10000), 0xFF: (8, 0x100000000)}
_MAX_ITEM_VALUE = 0x2000000
_MAX_JUMBLE_LENGTH = 4194368


def _checksum(payload):
    return hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]


def _base58check_encode(payload):
    raw = payload + _checksum(payload)
    leading = len(raw) - len(raw.lstrip(b"\0"))
    number = int.from_bytes(raw, "big")
    digits = []
    while number:
        number, digit = divmod(number, 58)
        digits.append(_BASE58[digit])
    return "1" * leading + "".join(reversed(digits))


def _base58check_decode(address):
    number = 0
    for char in address:
        digit = _BASE58.find(char)
        if digit < 0:
            raise ValueError("bad base58 character")
        number = number * 58 + digit
    leading = len(address) - len(address.lstrip("1"))
    raw = b"\0" * leading + number.to_bytes((number.bit_length() + 7) // 8, "big")
    if len(raw) < 4:
        raise ValueError("bad address length")
    payload, checksum = raw[:-4], raw[-4:]
    if not hmac.compare_digest(_checksum(payload), checksum):
        raise ValueError("bad checksum")
    return payload


def _polymod(values):
    checksum = 1
    for value in values:
        top = checksum >> 25
        checksum = ((checksum & 0x1FFFFFF) << 5) ^ value
        for bit, generator in enumerate(_BECH32_GENERATORS):
            if (top >> bit) & 1:
                checksum ^= generator
    return checksum


def _expand_hrp(hrp):
    return [ord(char) >> 5 for char in hrp] + [0] + [ord(char) & 31 for char in hrp]


def _convert_bits(values, source_bits, target_bits, pad):
    accumulator = 0
    pending = 0
    converted = []
    mask = (1 << target_bits) - 1
    accumulator_mask = (1 << (source_bits + target_bits - 1)) - 1
    for value in values:
        accumulator = ((accumulator << source_bits) | value) & accumulator_mask
        pending += source_bits
        while pending >= target_bits:
            pending -= target_bits
            converted.append((accumulator >> pending) & mask)

    remainder = (accumulator << (target_bits - pending)) & mask
    if pad and pending:
        converted.append(remainder)
    if not pad and (pending >= source_bits or remainder):
        raise ValueError("bad padding")
    return converted


def _bech32_encode(hrp, payload, variant):
    words = _convert_bits(payload, 8, 5, pad=True)
    checksum = _polymod(_expand_hrp(hrp) + words + [0] * 6) ^ variant
    words.extend((checksum >> shift) & 31 for shift in range(25, -1, -5))
    return hrp + "1" + "".join(_BECH32_ALPHABET[word] for word in words)


def _bech32_decode(address):
    if not all(33 <= ord(char) <= 126 for char in address):
        raise ValueError("bad bech32 character")
    if address != address.lower() and address != address.upper():
        raise ValueError("mixed case")
    hrp, _, encoded = address.lower().rpartition("1")
    if not 1 <= len(hrp) <= 83 or len(encoded) < 6:
        raise ValueError("bad bech32 length")
    words = [_BECH32_ALPHABET.find(char) for char in encoded]
    if -1 in words:
        raise ValueError("bad bech32 character")
    variant = _polymod(_expand_hrp(hrp) + words)
    if variant not in (_BECH32, _BECH32M):
        raise ValueError("bad checksum")
    payload = bytes(_convert_bits(words[:-6], 5, 8, pad=False))
    return hrp, payload, variant


def _jumble_split(data, minimum):
    if not minimum <= len(data) <= _MAX_JUMBLE_LENGTH:
        raise ValueError("bad jumble length")
    left = min(64, len(data) // 2)
    return data[:left], data[left:]


def _xor(left, right):
    return bytes(a ^ b for a, b in zip(left, right))


def _jumble_h(round_index, left, right):
    person = b"UA_F4Jumble_H" + bytes((round_index, 0, 0))
    return _xor(left, hashlib.blake2b(right, digest_size=len(left), person=person).digest())


def _jumble_g(round_index, left, right):
    prefix = b"UA_F4Jumble_G" + bytes((round_index,))
    stream = b"".join(
        hashlib.blake2b(left, person=prefix + block.to_bytes(2, "little")).digest()
        for block in range((len(right) + 63) // 64)
    )
    return _xor(right, stream)


def _f4jumble(data, minimum):
    left, right = _jumble_split(data, minimum)
    right = _jumble_g(0, left, right)
    left = _jumble_h(0, left, right)
    right = _jumble_g(1, left, right)
    left = _jumble_h(1, left, right)
    return left + right


def f4jumble(data: bytes) -> bytes:
    return _f4jumble(data, 48)


def f4jumble_inv(data: bytes) -> bytes:
    left, right = _jumble_split(data, 48)
    left = _jumble_h(1, left, right)
    right = _jumble_g(1, left, right)
    left = _jumble_h(0, left, right)
    right = _jumble_g(0, left, right)
    return left + right


def _compact_size(value):
    if not 0 <= value <= _MAX_ITEM_VALUE:
        raise ValueError("compactSize out of range")
    if value < 0xFD:
        return bytes((value,))
    if value <= 0xFFFF:
        return b"\xfd" + value.to_bytes(2, "little")
    return b"\xfe" + value.to_bytes(4, "little")


def _read_compact_size(data, offset):
    if offset >= len(data):
        raise ValueError("truncated compactSize")
    value = data[offset]
    offset += 1
    if value < 0xFD:
        return value, offset

    width, minimum = _COMPACT_SIZES[value]
    end = offset + width
    if end > len(data):
        raise ValueError("truncated compactSize")
    value = int.from_bytes(data[offset:end], "little")
    if value < minimum:
        raise ValueError("noncanonical compactSize")
    if value > _MAX_ITEM_VALUE:
        raise ValueError("compactSize out of range")
    return value, end


def _ua_padding(hrp):
    return hrp.encode("ascii").ljust(16, b"\0")


def encode_unified(items, hrp) -> str:
    """Serialize a UA payload, including intentionally invalid test payloads."""
    if hrp not in _UA_NETWORKS:
        raise ValueError("unsupported hrp")
    encoded = b"".join(
        _compact_size(code) + _compact_size(len(value)) + value
        for code, value in sorted(items)
    )
    # ZIP-316's 38-byte transport makes the transparent-only negative fixture
    # representable. The Revision 0 decoder retains its 48-byte minimum.
    return _bech32_encode(hrp, _f4jumble(encoded + _ua_padding(hrp), 38), _BECH32M)


def _decode_unified(hrp, payload):
    encoded = f4jumble_inv(payload)
    if encoded[-16:] != _ua_padding(hrp):
        raise ValueError("bad padding")
    data = encoded[:-16]
    items = {}
    offset = 0
    previous = -1
    while offset < len(data):
        code, offset = _read_compact_size(data, offset)
        length, offset = _read_compact_size(data, offset)
        end = offset + length
        if end > len(data):
            raise ValueError("truncated receiver")
        if code <= previous:
            raise ValueError("items not sorted")
        if code in _RECEIVER_LENGTHS and length != _RECEIVER_LENGTHS[code]:
            raise ValueError("bad receiver length")
        if 0xE0 <= code <= 0xFC:
            raise ValueError("unsupported mandatory metadata")
        items[code] = data[offset:end]
        previous = code
        offset = end
    if 0 in items and 1 in items:
        raise ValueError("multiple transparent receivers")
    if 2 not in items and 3 not in items:
        raise ValueError("no shielded receiver")
    return items


def _empty_result(address):
    return {
        "input": address[:120] if address is not None else "",
        "valid": False,
        "error": None,
        "kind": "unknown",
        "network": None,
        "alsoValidOn": [],
        "receivers": [],
        "hasTransparent": False,
        "hasShielded": False,
        "shieldedTypes": [],
        "hasUnknownReceivers": False,
        "metadataTypecodes": [],
        "mustUnderstandTypecodes": [],
    }


def _mark_valid(result, kind, network, receiver_codes, also_valid_on=()):
    receivers = [
        {"type": _RECEIVER_TYPES.get(code, "unknown"), "typecode": code}
        for code in receiver_codes
    ]
    shielded_types = sorted({item["type"] for item in receivers if item["typecode"] in (2, 3)})
    result.update(
        valid=True, kind=kind, network=network, receivers=receivers,
        alsoValidOn=list(also_valid_on),
        hasTransparent=any(item["typecode"] in (0, 1) for item in receivers),
        hasShielded=kind == "sprout" or bool(shielded_types), shieldedTypes=shielded_types,
        hasUnknownReceivers=any(item["type"] == "unknown" for item in receivers),
    )


def _encode_receiver(raw, length, network, networks, variant):
    if len(raw) != length:
        raise ValueError("bad receiver length")
    for hrp, candidate in networks.items():
        if candidate == network:
            return _bech32_encode(hrp, raw, variant)
    raise ValueError("unsupported network")


def encode_sapling(raw43, network) -> str:
    return _encode_receiver(raw43, 43, network, _SAPLING_NETWORKS, _BECH32)


def encode_transparent(kind, hash20, network) -> str:
    if len(hash20) != 20:
        raise ValueError("bad receiver length")
    if network == "regtest":
        network = "test"
    prefix = _TRANSPARENT_PREFIXES.get((kind, network))
    if prefix is None:
        raise ValueError("unsupported receiver or network")
    return _base58check_encode(prefix + hash20)


def encode_tex(hash20, network) -> str:
    return _encode_receiver(hash20, 20, network, _TEX_NETWORKS, _BECH32M)


def _classify_base58(address, result):
    payload = _base58check_decode(address)
    prefix = payload[:2]
    if prefix in _TRANSPARENT_TYPES:
        kind, network = _TRANSPARENT_TYPES[prefix]
        if len(payload) != 22:
            raise ValueError("bad address length")
        code = 0 if kind == "p2pkh" else 1
        address_kind, codes = "transparent", (code,)
    elif prefix in _SPROUT_NETWORKS:
        if len(payload) != 66:
            raise ValueError("bad address length")
        network = _SPROUT_NETWORKS[prefix]
        address_kind, codes = "sprout", ()
    else:
        raise ValueError("unknown prefix")
    also_valid_on = ("regtest",) if network == "test" else ()
    _mark_valid(result, address_kind, network, codes, also_valid_on)


def _classify_bech32(address, result):
    hrp, payload, variant = _bech32_decode(address)
    if hrp in _SAPLING_NETWORKS:
        if variant != _BECH32:
            raise ValueError("bad checksum variant")
        if len(payload) != 43:
            raise ValueError("bad receiver length")
        _mark_valid(result, "sapling", _SAPLING_NETWORKS[hrp], (2,))
        return

    if hrp not in _UA_NETWORKS and hrp not in _TEX_NETWORKS:
        raise ValueError("unsupported hrp")
    if variant != _BECH32M:
        raise ValueError("bad checksum variant")
    if hrp in _TEX_NETWORKS:
        if len(payload) != 20:
            raise ValueError("bad receiver length")
        _mark_valid(result, "tex", _TEX_NETWORKS[hrp], (0,))
        return

    items = _decode_unified(hrp, payload)
    receivers = [code for code in items if not 0xC0 <= code <= 0xDF]
    _mark_valid(result, "unified", _UA_NETWORKS[hrp], receivers)
    result["metadataTypecodes"] = [code for code in items if 0xC0 <= code <= 0xDF]


def classify(address) -> dict:
    address = str.__str__(address) if issubclass(type(address), str) else None
    result = _empty_result(address)
    if address is None:
        result["error"] = "not a string"
        return result
    if len(address) > 1024:
        result["error"] = "too long"
        return result
    if not address or address != address.strip():
        result["error"] = "empty input or surrounding whitespace"
        return result

    try:
        hrp = address.lower().rpartition("1")[0]
        if address.startswith(_BASE58_PREFIXES) and hrp not in _SAPLING_NETWORKS:
            _classify_base58(address, result)
        else:
            _classify_bech32(address, result)
    except ValueError as error:
        result["error"] = str(error)
    return result
