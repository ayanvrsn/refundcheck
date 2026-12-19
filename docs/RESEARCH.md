# Public MAYAChain refund records

On 2026-12-19 UTC, two pages of [MAYAChain mainnet Midgard refund actions](https://midgard.mayachain.info/v2/actions?type=refund&asset=ZEC.ZEC&limit=50) returned 100 distinct records dated 2026-10-20 through 2026-12-15 UTC. Each record had status `success` and one native ZEC outbound leg. Midgard published both the recipient address and a positive native ZEC amount on every leg, including all five with a Sapling recipient address.

| Metric | Observed |
| --- | ---: |
| Unique action records | 100 |
| Successful refund actions with native ZEC outbound | 100 |
| Native ZEC outbound legs | 100 |
| Legs with a public recipient address | 100 |
| Legs with a public positive native ZEC amount | 100 |
| Legs with both fields | 100 |
| Legs with a valid mainnet transparent address | 95 |
| Legs with a valid mainnet Sapling address | 5 |

Run from the RefundCheck repository root with Python 3:

```sh
python3 -m probes.maya_research
python3 -m unittest probes.test_maya_research
```

The script queries `type=refund&asset=ZEC.ZEC&limit=50` and passes Midgard's `meta.nextPageToken` as `nextPageToken` for the second page. It removes exact duplicate action records and counts outbound legs containing `ZEC.ZEC` on successful refunds. One action can include multiple outbound legs. The address classifier checks network and encoding, and the amount count checks for a positive decimal string in a native ZEC coin on the leg. The output includes aggregate counts and day-level bounds. Raw recipient addresses, transaction IDs, amounts and page tokens stay out of the output.

This is a live sample of indexed provider records. A rerun can return different pages, and the sample supports no estimate for all MAYA refunds or other providers. Midgard's `success` field and Sapling address classification establish what the provider published. The probe performs no Zcash transaction lookup, pool verification or wallet receipt verification.
