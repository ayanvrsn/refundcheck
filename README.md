# RefundCheck

RefundCheck helps wallet support and developer teams investigate Zcash swap refunds. **Refund Desk** separates what the swap provider reported, what the blockchain evidence shows, and what the receiving wallet recorded. Support can also triage a normalized local JSON case without contacting a provider. Its offline demo makes clear when to request a wallet receipt, confirm receipt, or investigate an amount mismatch.

The CLI also checks supported Tidepool quotes before deposit and replays recorded refund evidence. A shielded output alone does not prove that the provider kept the details private.

## Zcash Build Weekend 2026

**Category VI — Developer Tools & Infrastructure**
**Developer:** Ayan Abilbek · [English walkthrough](README.en.md)

RefundCheck gives wallet and swap developers three separate answers: did the wallet record a receipt, was the return output shielded on-chain, and did the provider keep the refund details private? A shielded output is not proof of confidentiality across the whole integration.

### What Refund Desk answers

A support operator can distinguish a provider-reported return from a verified wallet receipt and choose the next action. **Recorded MAYA regtest** checks public and wallet evidence from a saved run. **Review your case offline** accepts a small JSON with the provider's reported status and both amounts, then recommends what to verify next. Matching inputs are not proof of receipt, and the import never evaluates privacy. The shareable handoff includes no addresses, transaction IDs or amounts.

### Judge quickstart

Use the full public commit SHA referenced in the submission. From that checkout, with Python 3.9+ and Node.js 18+:

```sh
REFUNDCHECK_OFFLINE=1 python3 refund_check.py serve
```

Open the local URL printed in the terminal. Use **Refund Desk** to compare **No wallet receipt**, **Matching receipt** and **Amount mismatch**. Then, in **Examples**, replay the recorded MAYA regtest refund. With the default policy it passes, because the output is shielded and the wallet recorded receipt. The side-by-side comparison shows the same evidence failing the stricter provider-confidentiality policy. The checkbox chooses which result is used for the JSON export. This is an offline replay of a recorded case, not a live payment, a claim about all mainnet refunds, or a guarantee of anonymity.

Next, open **Review your case offline** → **Try a separate synthetic case**. The fictional Zcash swap reports 0.025 ZEC refunded, but the wallet observation says 0.0235 ZEC. The next action is to reconcile the amount and keep the case open. Change `walletReceivedZat` to `2500000` and choose **Triage case**: the amounts now match, but the recommendation is still to verify the original wallet record before closing. See the [input format and trust limits](docs/REFUND-DESK.md).

CLI fallbacks from the same checkout:

```sh
REFUNDCHECK_OFFLINE=1 python3 refund_check.py demo --preset refund-replay --json
REFUNDCHECK_OFFLINE=1 python3 refund_check.py demo --preset transparent-quote --json
```

The first replays a recorded Tidepool Testnet refund; the second is a separate, unfunded quote and intentionally exits with code 1 to signal the transparent address. Neither creates a transaction. The optional wallet receipt is a local observation, not proof of key ownership.

### Wallet tools

- **Developer decision (JSON):** copy a redacted recorded-regtest result. The [release gate](release_gate/README.md) checks whether an expected result changes between versions.
- **Wallets:** compare details shown in Zingo PC, Unstoppable Wallet or another wallet. It is a [manual offline check](docs/wallet-compatibility.md), not native wallet integration or proof of private receipt.

### Prior work and AI assistance

The [pre-event public prototype](https://github.com/ayanvrsn/refundcheck/commit/f040e1807c36fbdfb9a7346f05ed22ea385ac650) already included the CLI, local web app, Tidepool quote checks and recorded examples. This build adds interactive replay checks, a developer-facing Python integration interface, and Refund Desk with offline import and a separate synthetic support case. RefundCheck uses Tidepool, MAYAChain and Zcash nodes as external sources. AI assistants contributed to implementation, tests, documentation and demo preparation.

[Competition rules](https://buildz.cash/#rules) · [README template](https://buildz.cash/guides/PROJECT-README-TEMPLATE.md)

## Install with Homebrew

For Build Weekend judging, use the exact submitted Git commit and [Judge quickstart](#judge-quickstart), not the packaged release.

```sh
brew install ayanvrsn/refundcheck/refundcheck
refundcheck --version
refundcheck demo
refundcheck demo --preset refund-replay --json
```

Run any saved scenario without a browser or network. An individual preset preserves exit codes 0, 1 and 2.

Use `refundcheck preflight --help`, `refundcheck audit --help` and `refundcheck demo --help` for command-specific help. For a signed order, `refundcheck audit --promise promise.json --wallet receipt.json` reads the deposit address from the promise. An explicit deposit address or replay must match the same order.

## Can a private refund be promised?

A wallet wants to tell the user, “If the swap fails, your funds will go back to a shielded address.” RefundCheck determines whether the wallet can make that promise before funds are sent.

| Scenario | Expected result | CLI command |
|---|---|---|
| S1. Transparent address in a signed Tidepool quote | `no` · `TRANSPARENT_ADDRESS` | `python3 refund_check.py preflight --quote examples/new-unfunded-quote.json --require shielded --json` |
| S2. Refund after cancellation, with wallet receipt and promise | 0.004 TAZ was refunded. The wallet confirmed receipt. The output address and amount are visible on-chain. `PROMISE_WARNING_CONFIRMED` | `python3 refund_check.py audit --replay examples/tidepool-audit.json --wallet evidence/tidepool/wallet-receipt.json --promise examples/tidepool-promise.json --require received --require promise --json` |
| S3. Unified address with multiple receivers | `unknown` · `UA_RECEIVER_CHOICE_UNKNOWN` | `python3 refund_check.py preflight --provider maya-mainnet --refund-to "$(python3 -c 'import json; print(json.load(open("examples/fixtures/addresses.json"))["addresses"]["ua-main-t-s-o"])')" --require shielded --json` |
| S4. MAYA Sapling refund on regtest | `yes` · `SHIELDED_SUPPORTED` | `python3 refund_check.py preflight --provider maya-regtest --refund-to "$(python3 -c 'import json; print(json.load(open("evidence/maya/order.json"))["destination"])')" --require shielded --json` |

| Verdict | Wallet action | Exit code with `--require shielded` |
|---|---|---|
| `yes` | You may show a private-refund promise with this caveat. audit confirms it after the transaction. | 0 |
| `no` | Do not show a private-refund promise. Warn the user, or stop if they chose a private refund. | 1 |
| `unknown` | Do not show a private-refund promise. Show a neutral warning and check the refund with audit after the transaction. | 2 |
| `risk` | Stop the operation: change the refund address or the provider. | 1 |

```sh
python3 refund_check.py preflight --quote quote.json --require shielded --json --promise-out promise.json
# 0 means the wallet can promise; 1 means warn or stop; 2 means undetermined
```

The S1 report contains a `refundPrivacy` object. The excerpt below shows only the English message fields.

```json
{
  "schema": "refundcheck/refund-privacy/v1",
  "canPromisePrivateRefund": "no",
  "code": "TRANSPARENT_ADDRESS",
  "provider": {
    "id": "tidepool-testnet",
    "label": "Tidepool Testnet",
    "network": "test"
  },
  "refundTo": "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x",
  "address": {
    "input": "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x",
    "valid": true,
    "error": null,
    "kind": "transparent",
    "network": "test",
    "alsoValidOn": [
      "regtest"
    ],
    "receivers": [
      {
        "type": "p2pkh",
        "typecode": 0
      }
    ],
    "hasTransparent": true,
    "hasShielded": false,
    "shieldedTypes": [],
    "hasUnknownReceivers": false,
    "metadataTypecodes": [],
    "mustUnderstandTypecodes": []
  },
  "basis": [
    {
      "pool": "transparent",
      "level": "verified-own-run",
      "evidence": [
        "evidence/tidepool/observer-refund.json",
        "evidence/tidepool/wallet-receipt.json"
      ]
    }
  ],
  "userMessage": {
    "en": "This Tidepool Testnet order uses a transparent refund address. If a refund happens, the output address and amount will be visible on-chain."
  },
  "developerHint": {
    "en": "Do not show a private-refund promise. Warn the user, or stop if they chose a private refund."
  },
  "finalAnswerAfterRefund": false
}
```

The address type alone cannot answer the question. The verdict uses the refund address's receivers and the selected provider's confirmed capabilities, with evidence recorded in the [provider registry](providers.json).

**Limitations.** The verified Tidepool refund used a transparent output. MAYAChain's `yes` verdict draws on an own regtest run on v1.129.0 for regtest and a historical public record for mainnet. With a multi-receiver UA and no documented receiver-selection policy, the definitive answer comes from the refund. The [example promise](examples/tidepool-promise.json) was created retrospectively from a saved quote to demonstrate how the audit works.

Tidepool rejected the UA in a dry quote. S3 uses MAYAChain mainnet and runs without creating an order. [Dry quote results](evidence/tidepool/refund-address-probe.json)

## Get started in five minutes

You need Python 3.9+ and Node.js 18+ for Ed25519. No packages are required. Set `REFUND_NODE` to the absolute path to your Node.js executable if it is outside `PATH`. From the project directory, run `python3 refund_check.py serve` and open [RefundCheck](http://127.0.0.1:4325/).

1. In **Check order**, select a source and enter your deposit or refund address, or upload your signed quote. For a ready-made offline walkthrough, open **Examples** and select a scenario.
2. For your own order, select the deposit address source and paste the public `quote.depositAddress` assigned by Tidepool. You can also upload a signed JSON response from `/v0/quote`. A quote file can be checked offline. Public API disclosures are checked separately from the file.
3. After the refund, select the post-swap stage and use the same deposit address. RefundCheck reads the amount from the provider's terminal status, checks the original deposits, and verifies the outgoing Zcash transaction identified by the provider against the amount and address of the confirmed output. Without a wallet file, receipt stays undetermined.
4. Add a local `gettransaction REFUND_TXID` export from zecd or a `zcash-wallet-observation/v1` receipt. The check uses the txid, matching blockhash, confirmations, and receive entry with the address, output index, and amount. The export stays local to RefundCheck. Ownership of the private key requires separate evidence.

[Two verified examples](http://127.0.0.1:4325/#examples) · [Tidepool bridge and supported addresses](https://www.usetidepool.tech/docs/guides/bridge-zcash-testnet)

In **After swap**, upload `promise.json` to prefill the deposit address from the file and compare its verdict with the verified quote and the refund. The file records a local claim. Its timestamp and the provider’s correlation ID are unsigned metadata. If the original provider registry differs from the current registry, the historical verdict stays undetermined.

## MAYAChain mainnet

Select **EN** in the header to switch languages. Under **After swap**, select **MAYAChain mainnet** and enter the original Zcash deposit TXID. The audit compares Midgard's native ZEC refund action with the confirmed deposit and refund transactions from an independent Zcash observer. It reports the public Sapling, Orchard and Ironwood net pool inflows separately. An inflow alone leaves receipt unknown.

```sh
refundcheck audit --provider maya-mainnet --inbound-txid "$INBOUND_TXID" --json
```

Use `gettransaction` JSON for a transparent receipt. For shielded receipt, wrap the wallet’s address-scoped `z_listreceivedbyaddress` export in a local JSON object:

```sh
zcash-cli z_listreceivedbyaddress "$REFUND_ADDRESS" 1 |
  jq --arg address "$REFUND_ADDRESS" --arg blockHash "$REFUND_BLOCK_HASH" '{
    schema: "refundcheck/shielded-wallet/v1", address: $address, blockHash: $blockHash,
    notes: map({pool, txid, outindex, amountZat, confirmations, blockheight, change})
  }' > receipt.json
refundcheck audit --provider maya-mainnet --inbound-txid "$INBOUND_TXID" \
  --wallet receipt.json --require received --json
```

Set `REFUND_BLOCK_HASH` from the local node at the refund block height. The audit checks the exact recipient, block, pool, note indices and amount against the provider and observer data. The file is a local wallet observation and contains no keys or memos. Ironwood requires an export that identifies the pool explicitly. Signed promises and saved API replays remain available for Tidepool Testnet.

## CLI and release checks

```sh
# Offline example. The transparent test route exits 1.
python3 refund_check.py demo --preset transparent-quote

# Any supported signed quote or existing order
python3 refund_check.py preflight --quote quote.json --require shielded
python3 refund_check.py preflight --deposit-address "$DEPOSIT_ADDRESS" --json

# Audit your own order. The deposit address comes from the promise file.
python3 refund_check.py audit --promise promise.json \
  --wallet receipt.json --require received --require promise --save run.json

# Replay without network access, including signature and source consistency checks
python3 refund_check.py audit --replay run.json --wallet receipt.json --require received
python3 refund_check.py verify --case maya --require shielded --require received

# Check order parameters and verify a promise against recorded data
python3 refund_check.py preflight --provider maya-mainnet --refund-to "$(python3 -c 'import json; print(json.load(open("examples/fixtures/addresses.json"))["addresses"]["ua-main-t-s-o"])')" --require shielded --json
python3 refund_check.py preflight --provider maya-regtest --refund-to "$(python3 -c 'import json; print(json.load(open("evidence/maya/order.json"))["destination"])')" --require shielded --json
python3 refund_check.py audit --replay examples/tidepool-audit.json --wallet evidence/tidepool/wallet-receipt.json --promise examples/tidepool-promise.json --require received --require promise --json
```

Repeat `--require` to select multiple checks. `shielded` checks the expected or actual refund output. `provider-private` assesses whether the provider's public response discloses the address or order terms. `received` requires a matching record from the receiving wallet. Exit **0** means all selected requirements were satisfied, or the report is informational without selected requirements. Exit **1** means a requirement was violated. Exit **2** means insufficient data, invalid input, or an unavailable source. A failed requirement takes priority over an undetermined one. Each result has its own entry in JSON. For expired quotes, the report presents the recorded terms.

`--save` writes public responses to a new file. Supply the local wallet receipt separately when replaying the data. The [GitHub Actions workflow](.github/workflows/refund-policy.yml) expects this directory at the repository root. Runs on push and pull request check two recorded refunds, receipt in Sapling for the MAYA route, the matching Tidepool wallet entry, and rejection of the transparent route under `shielded`. CI uses recorded data and does not create swaps.

**Tidepool scope.** The adapter handles native TAZ with deposit and refund on the origin chain. Unsupported address types never receive an affirmative privacy verdict. Excess returned in a `SUCCESS` order is treated separately from cancellation. When the API lacks an unambiguous native outbound txid or the independent node has yet to confirm it, the check stays incomplete. The status source and observer see the public identifiers requested, and anyone with the deposit address can read the order terms in the public response. No private keys, recovery phrases, or viewing keys are required. The `--refund-to` mode evaluates the address and selected provider without verifying a quote signature.

**New integration check.** In addition to the completed 500,000-zatoshi order, the test used a [separate signed order](examples/new-unfunded-quote.json) for 475,000 zatoshis. The provider reported `PENDING_DEPOSIT` when checked. RefundCheck identified the conflict with the shielded refund requirement before funds were sent. The test left that order unfunded.

## Sprint results

| | Tidepool | MAYAChain |
|---|---|---|
| Environment | Public Zcash Testnet | Real MAYANode and Bifrost on a local mocknet with Zcash regtest |
| Reason | 0.004 TAZ deposited out of 0.005 TAZ, deadline expired | ZEC → MAYA.CACAO, price condition unmet, refund event with code 108 |
| Deposit | 400,000 zatoshis | 40,390,000 zatoshis |
| Wallet receipt | 400,000 zatoshis in transparent output 0 | 40,305,000 zatoshis in one decrypted Sapling note |
| Zcash block | 4,720,905 | 1,350 |
| What an observer sees | The refund output address and amount are public | The transparent output is treasury change. The public net inflow to Sapling is 40,305,000 zatoshis. The MAYA response links the recipient address and amount to the order. |

Provider data, chain observation, and wallet receipt give different evidence. The pool inflow alone cannot establish the value of an individual encrypted note. In the MAYA run the amounts matched. The decrypted note established receipt for an address belonging to the test wallet in the transaction reported by the provider.

- [Tidepool run data and public links](evidence/tidepool/README.md)
- [MAYA order](evidence/maya/order.json) · [cancellation event](evidence/maya/maya-refund-event.json) · [scheduled and signed refund](evidence/maya/maya-status.json) · [raw bytes and block inclusion from a separate node](evidence/maya/observer-refund.json) · [local decryption result](evidence/maya/wallet-and-observer.json)
- [Regtest checks and observer interface](probes/README.md)

## Versions and trust boundaries

The standard simulation build for the target `v1.135.2` stopped at an unavailable private TSS module. Public CI for this version contains separate records of successful refunds, outside the two recorded runs described here. [Build blocker](evidence/maya-build.json) · [Upstream CI](https://gitlab.com/mayachain/mayanode/-/jobs/17642836171).

The shielded run used the **official v1.129.0 tag**, Git commit `6d8d6bf1012a87da0915b64867b970408970d040`, with the signing library available. The mocknet was limited to the required nodes and pools. The standard `NewZECRefundActor(BaseAsset, Sapling)` submitted the order. The provider calculated, signed, and sent the refund. An earlier BTC-destination attempt was skipped because of the memo length limit. The verified run covers the local mocknet on v1.129.0. [Actor source for the tested release](https://gitlab.com/mayachain/mayanode/-/blob/v1.129.0/test/simulation/actors/zec_refund.go).

The [historical public MAYA mainnet refund](evidence/maya-historical.json) was examined read-only and is outside the two recorded runs. The experiment used no mainnet funds.

The Tidepool quote record is verified against the provider's key. Later status was obtained over HTTPS. The local receipt records what the wallet observed during the run. Offline verification matches recorded artifacts and leaves independent reproduction to a separate run. The package contains no private keys, seed phrases, or Sapling opening data.
