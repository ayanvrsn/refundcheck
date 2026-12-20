# Refund Desk: local case triage

Use the exact checkout you want to review:

```sh
REFUNDCHECK_OFFLINE=1 python3 refund_check.py serve
```

Open the displayed loopback URL. Choose **EN** if needed. In **Refund Desk → Review your case offline**, select **Try a separate synthetic case**. It is a fictional cancelled swap, not MAYA data and not a recorded transaction. The provider reports a refund of 0.025 ZEC; an operator sees 0.0235 ZEC in a wallet and needs to reconcile the shortfall. The Desk recommends checking fees and the original wallet record, and escalating to the provider if the discrepancy persists. It does not establish the cause of the difference.

- Change `walletReceivedZat` to `2500000`, then select **Triage case**. The inputs match, but the Desk asks you to verify the original wallet record before closing the case.
- Change the field to `null` and triage again. The Desk asks for the wallet amount and says to keep the case open.
- Download the [sample](../examples/refund-desk-synthetic.json) to adapt it to your own case, or edit the browser template. The same intake works from **Open a JSON file**. Triage an edited sample as operator input: it no longer carries the built-in demo label.

## Input contract

Supply a UTF-8 JSON object no larger than 2,048 bytes. All four keys are required; unknown/duplicate keys, unsupported schema versions, non-integer amounts, strings instead of amounts, and empty/oversized input are rejected. Enter amounts in the smallest unit (1 ZEC = 100,000,000 zatoshi).

| Field | Accepted value |
| --- | --- |
| `schema` | Exactly `"refundcheck.support-case.v1"` |
| `providerStatus` | `"reported_sent"` (provider claims it has sent the refund), `"pending"`, or `"unknown"` |
| `expectedZat` | Amount due per provider in whole zatoshi (1 through 2,100,000,000,000,000), or `null` if unknown |
| `walletReceivedZat` | Amount observed by the operator in the wallet for the same refund, in the same units and range, or `null` if unknown |

The operator must associate the two observations with the same refund using authorized source records outside this import; amounts alone do not identify a transaction. Never include wallet exports, addresses, transaction or order IDs, memos, names, private/viewing keys, or seed phrases. The editor only accepts this minimal schema for evaluation. Use an approved local environment if the amounts themselves are confidential.

The browser passes the case only to its loopback RefundCheck process for validation and comparison. The app does not persist case inputs, make network requests to outside services, or send transactions on this path. The **Redacted support handoff** has only fixed provenance and status/action fields, never the input amounts or raw case fields. Before sharing any handoff, follow your support team's disclosure rules.

| State when triaging | Next action |
| --- | --- |
| Provider did not report dispatch | Verify the provider's status first |
| Dispatch reported, expected amount unknown | Request the provider's expected amount |
| Dispatch reported, wallet amount absent | Request the wallet amount; keep the case open |
| Both amounts differ | Reconcile against order records and relevant fees; escalate if unresolved |
| Both amounts match | Verify the original wallet record manually before closing |

This is a support decision aid, not a blockchain/receipt verifier for imported data. It does not confirm settlement, match wallet ownership, determine destination privacy, or close a ticket. For verifiable recorded evidence separate from operator input, switch to **Recorded MAYA regtest**. The [CLI and recorded Tidepool Testnet replay](../README.en.md#judge-quickstart-refund-desk) are separate from the synthetic example.
