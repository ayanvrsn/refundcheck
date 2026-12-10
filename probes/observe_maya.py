"""Read-only historical cross-check. Uses only the Python standard library."""
import json
from urllib.request import Request, urlopen

INBOUND = "1b1444731773450daca6b29a5f4285032ed48d3860985d3000b0c1ce8d82f8c2"
SOURCE = "https://midgard.mayachain.info/v2/actions?txid=" + INBOUND.upper()
SCAN = "https://api.mainnet.cipherscan.app/api/tx/"


def read(url):
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=20) as response:
        return json.load(response)


def one(values, label):
    found = list(values)
    if len(found) != 1:
        raise ValueError(f"{label}: expected a single match, found {len(found)}")
    return found[0]


def observe():
    entries = read(SOURCE)["actions"]
    action = one((item for item in entries if item["type"] == "refund" and item["status"] == "success"
                  and any(tx["txID"].lower() == INBOUND for tx in item["in"])), "provider refund action")
    out = one((tx for tx in action["out"] if any(c["asset"] == "ZEC.ZEC" for c in tx["coins"])), "native ZEC outbound")
    txid = out["txID"].lower()
    if txid == INBOUND:
        raise ValueError("the deposit cannot be its refund")
    amount = int(one((c for c in out["coins"] if c["asset"] == "ZEC.ZEC"), "outbound ZEC")["amount"])
    tx = read(SCAN + txid)
    if tx["txid"].lower() != txid or not tx["isCanonical"] or tx["status"] != "confirmed" or int(tx["confirmations"]) < 1:
        raise ValueError("unconfirmed or mismatched outbound on the Zcash observer")
    return {"network": "zcash-mainnet", "classification": "historical public record, not our run",
            "provider_source": SOURCE, "chain_source": SCAN + txid, "inbound_txid": INBOUND,
            "refund_txid": txid, "provider_refund_zat": amount, "provider_publishes_recipient": bool(out["address"]),
            "provider_recipient_type": "Sapling" if out["address"].startswith("zs1") else "other",
            "block_height": int(tx["blockHeight"]), "block_hash": tx["blockHash"],
            "public_net_increase_sapling_zat": -int(tx["valueBalanceSaplingZat"]),
            "recipient_receipt": None, "eligible_for_own_sprint_pair": False}


if __name__ == "__main__":
    print(json.dumps(observe(), indent=2))
