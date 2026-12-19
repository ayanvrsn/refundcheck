# RefundCheck Release Gate (standalone prototype)
Turn the UI's redacted **Developer decision (JSON)** into a simple CI regression check.
No extra dependency, network, wallet, or secret is needed; Python 3.9+.
This checks a local application result, not the blockchain or the authenticity of a file.
Do not treat PASS as a promise of refund privacy.

```sh
python3 refundcheck_release_gate.py recorded-regtest.json --expect hold     # 0
python3 refundcheck_release_gate.py recorded-regtest.json                     # 1
python3 -m unittest -v                                                        # 8 tests
```

The included fixture mirrors the exported strict regtest decision: receipt and shielded
output confirmed, provider confidentiality false. Expecting `hold` demonstrates that an
honest refusal is stable; a surprising flip produces a CI failure. Without an explicit
baseline, exit 0 means only ready for human review under the strict policy.
Exit 2 means malformed, unsupported or non-redacted input, never a green build.
Copy the JSON from the existing Developer Decision panel (separate patch), save it as a
local file, and pass its filename instead of the sample. This bundle has not been merged
into the RefundCheck repository or its workflow.
