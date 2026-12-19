# Python SDK (early integration)

The importable module is `refundcheck.py` in this checkout. PyPI packaging is deferred.
Pass a quote obtained by your integration; no demo or fixture is loaded automatically.

```python
from refundcheck import QuoteRejected, check_quote, load_quote

quote = load_quote("quote-from-provider.json")
try:
    result = check_quote(quote, requirements=("shielded",))
except QuoteRejected as exc:
    # Unknown, rejected, expired, or otherwise invalid quotes must stop the flow.
    raise RuntimeError(f"Do not proceed with deposit: {exc}") from exc

print(result["decision"], result["deadline"])
```

`check_quote` verifies the provider signature with the existing Node verifier and
runs the existing Tidepool preflight policy. It returns the report only on a passing preflight (`pass` or `observed`);
unknown or failed decisions and expired quotes raise `QuoteRejected`. Node.js must
be available (or selected through `REFUND_NODE`). The caller owns quote retrieval.
