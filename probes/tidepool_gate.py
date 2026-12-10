"""Acceptance gate for captured provider, independent node and local-wallet artifacts.

No signing, wallet keys or network writes. The provider status is its HTTPS claim;
the local wallet receipt is an operator observation, not a transferable ZK proof.
"""
from urllib.parse import urlsplit
import re

HASH = re.compile(r"^[0-9a-f]{64}$")
TAZ = "nep141:zec.tp-omft.testnet"


class EvidenceError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise EvidenceError(message)


def refund_hash(state):
    native = set()
    for leg in state.get("tidepool", {}).get("explorer", []):
        label = leg.get("label", "").lower()
        parts = urlsplit(leg.get("url", ""))
        path = parts.path.rstrip("/").split("/")
        if (parts.scheme == "https" and parts.hostname == "blockexplorer.one"
                and path[:-1] == ["", "zcash", "testnet", "tx"]
                and "refund" in label and "zcash" in label and "sweep" not in label
                and HASH.fullmatch(path[-1].lower())):
            native.add(path[-1].lower())
    require(len(native) == 1, "Missing unique provider-labelled native Zcash refund")
    return native.pop()


def confirmed_output(tx, txid, address, amount):
    require(tx.get("txid") == txid and tx.get("isCanonical") is True and tx.get("status") == "confirmed"
            and int(tx.get("confirmations") or 0) >= 1 and HASH.fullmatch(tx.get("blockHash") or ""),
            "Observer did not confirm the expected Zcash transaction")
    rows = [o for o in tx.get("outputs", []) if o.get("address") == address and int(o["value"]) == amount]
    require(len(rows) == 1, "Observer output does not match address and exact amount")
    return int(rows[0]["vout_index"])


def check(quote, state, deposit, outbound, receipt):
    request = quote["quoteRequest"]
    terms = quote["quote"]
    require(state.get("quoteResponse") == quote and state["correlationId"] == quote["correlationId"],
            "Order and provider status differ")
    require(request.get("dry") is False and request["originAsset"] == TAZ and request["refundType"] == "ORIGIN_CHAIN"
            and request["depositType"] == "ORIGIN_CHAIN" and int(request["amount"]) == 500000
            and int(terms["amountIn"]) == 500000, "Not the intended native TAZ order")
    details = state["swapDetails"]
    require(state["status"] == "REFUNDED" and details.get("refundReason") == "PARTIAL_DEPOSIT",
            "Provider has not reported a terminal partial-deposit refund")
    expected = int(details.get("refundedAmount") or 0)
    require(expected == 400000 and int(details.get("depositedAmount") or 0) == expected,
            "Incorrect refunded or deposited amount")
    txid = refund_hash(state)
    depid = deposit["txid"]
    require(HASH.fullmatch(depid) and depid != txid, "Deposit and refund must be different transactions")
    require(any(leg.get("hash", "").lower() == depid for leg in details.get("originChainTxHashes", []))
            and any(leg.get("hash", "").lower() == txid for leg in details.get("destinationChainTxHashes", [])),
            "Provider did not link the deposit and refund transactions")
    confirmed_output(deposit, depid, terms["depositAddress"], expected)
    # Either the original deposit or its sweep can also appear in top-level hash lists.
    # Those lists alone do not identify a refund. Only the labelled native outbound is accepted.
    require(outbound.get("txid") == txid, "Supplied txid is not the provider's refund txid")
    vout = confirmed_output(outbound, txid, request["refundTo"], expected)
    require(0 < int(deposit["blockHeight"]) <= int(outbound["blockHeight"]),
            "Refund block predates the deposit")
    require(receipt is not None, "Independent local-wallet receipt is missing")
    require(receipt.get("network") == "test" and receipt.get("observedTxid") == txid
            and receipt.get("quoteCorrelationId") == quote["correlationId"] and receipt.get("depositTxid") == depid,
            "Wallet receipt belongs to a different run or transaction")
    require(receipt.get("amountZat") == expected and receipt.get("address") == request["refundTo"]
            and receipt.get("vout") == vout, "Wallet address, outpoint or exact amount does not match")
    require(receipt.get("pool") == "transparent" and receipt.get("category") == "receive"
            and receipt.get("spendable") is True and int(receipt.get("confirmations") or 0) >= 1,
            "Wallet has not confirmed ownership of the transparent output")
    require(receipt.get("blockhash") == outbound["blockHash"], "Wallet and observer disagree on block hash")
    require(int(receipt.get("blockheight") or 0) == int(outbound["blockHeight"]),
            "Wallet and observer disagree on height")
    return {"order":quote["correlationId"], "deposit_txid":depid, "refund_txid":txid, "network":"zcash-testnet",
            "refund_zat":expected, "pool":"transparent", "vout":vout, "height":int(outbound["blockHeight"]),
            "block_hash":outbound["blockHash"], "public_amount_and_address":True, "recipient_confirmed":True}
