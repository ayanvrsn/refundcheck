"""Cross-check the MAYA order against an independently decoded, recipient-owned note."""
import re

from probes.zcash_addr import classify

HASH = re.compile(r"^[a-f0-9]{64}$", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(status, inbound, requested_address, receipt):
    require(receipt is not None, "No local Sapling receipt")
    inbound = inbound.lower()
    origin = status["tx"]
    require(HASH.fullmatch(inbound) and origin["id"].lower() == inbound and origin["chain"] == "ZEC",
            "MAYA order does not match the original native ZEC deposit")
    require(status["stages"].get("outbound_signed", {}).get("completed") is True,
            "MAYA did not complete signing of the outbound")
    # This sprint selects the upstream pure-Sapling actor only. A UA would need
    # verified receiver normalization. Never treat arbitrary recipients as equal.
    memo = origin.get("memo", "").split(":")
    destination = memo[2].split("/") if len(memo) >= 4 else []
    address = classify(requested_address)
    require(address["valid"] and address["kind"] == "sapling" and address["network"] == "regtest"
            and memo[0].upper() in {"=", "SWAP", "S"}
            and len(destination) == 2 and destination[0] and destination[1] == requested_address,
            "Original order's refund address differs")
    plans = [x for x in status["planned_out_txs"] if x.get("refund") is True and
             x["coin"]["asset"] == "ZEC.ZEC" and x["to_address"] == requested_address]
    require(len(plans) == 1, "No unique native refund plan for this receiver")
    entries = [x for x in status["out_txs"] if x["chain"] == "ZEC" and
               x.get("memo", "").upper().split(":")[:2] == ["REFUND", inbound.upper()] and
               x["to_address"] == requested_address]
    require(len(entries) == 1, "No single signed MAYA refund for this deposit")
    out = entries[0]
    txid = out["id"].lower()
    require(HASH.fullmatch(txid) and txid != inbound, "Invalid outbound or deposit substituted as refund")
    amounts = [int(c["amount"]) for c in out["coins"] if c["asset"] == "ZEC.ZEC"]
    require(len(amounts) == 1 and amounts[0] > 0, "Missing exact signed refund amount")
    require(receipt.get("deposit_txid") == inbound and receipt.get("refund_txid") == txid,
            "Observer receipt is for a different transaction")
    require(receipt.get("network") == "zcash-regtest" and receipt.get("receiver_pool") == "sapling"
            and receipt.get("expected_address") == requested_address, "Wrong network, pool or recipient")
    require(receipt.get("received_zat") == amounts[0] and receipt.get("decrypted_matching_outputs", 0) > 0,
            "Wallet did not decrypt the expected amount")
    require(int(receipt.get("confirmations", 0)) > 0 and HASH.fullmatch(receipt.get("block_hash") or ""),
            "Missing canonical-block observation")
    return {"provider":"MAYAChain","refund_txid":txid,"deposit_txid":inbound,"received_zat":amounts[0],
            "pool":"sapling","provider_publishes_amount_and_destination":True,
            "public_sapling_balance_zat":receipt["public_sapling_balance_zat"],
            "transparent_outputs":receipt["transparent_outputs"],"recipient_confirmed":True}
