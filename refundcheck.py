"""Importable, fail-closed quote checks for RefundCheck integrations."""
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from probes.tidepool_live import preflight
from refund_check import signed


class QuoteRejected(ValueError):
    """Quote could not be verified or does not meet the requested policy."""


def check_quote(quote, *, requirements=("shielded",), now=None):
    """Verify a signed Tidepool quote. Raises QuoteRejected on any non-pass result."""
    if not isinstance(quote, dict):
        raise QuoteRejected("quote must be a JSON object")
    try:
        report = preflight(quote, signed, requirements, now=now)
        if report.get("expired"):
            raise QuoteRejected("quote has expired")
        if report.get("decision") not in ("pass", "observed"):
            raise QuoteRejected("quote decision is " + str(report.get("decision", "unknown")))
        return report
    except QuoteRejected:
        raise
    except Exception as exc:
        raise QuoteRejected(str(exc)) from exc


def load_quote(path):
    """Load caller-supplied JSON quote; never substitutes bundled examples."""
    import json
    import os
    with open(os.fspath(path), encoding="utf-8") as stream:
        return json.load(stream)
