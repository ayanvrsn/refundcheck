"""Compare Tidepool Testnet dry quotes for public fixture addresses."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from .tidepool_live import BASE, NoRedirect


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = BASE + "/v0/quote"
FIXTURES = ("sapling-test", "ua-test-t-s-o", "ua-test-s-o", "tex-test")


def _blocked(status, headers, body):
    return (
        status in (401, 403, 407, 429) or headers.get("WWW-Authenticate") is not None
        or headers.get("cf-mitigated") == "challenge"
        or any(term in body.lower() for term in ("captcha", "api key required", "authentication required"))
    )


def _probe(opener, template, fixture, address):
    now = datetime.now(timezone.utc)
    body = {**template, "dry": True, "refundTo": address,
            "deadline": (now + timedelta(minutes=12)).isoformat(timespec="seconds")}
    if body["dry"] is not True:
        raise ValueError("Only dry quotes are allowed")
    request = Request(ENDPOINT, json.dumps(body).encode("utf-8"),
                      {"Content-Type": "application/json", "Accept": "application/json",
                       "User-Agent": "RefundCheck/1.0"}, method="POST")
    status, response_address, stop = None, None, None
    outcome = "error"
    try:
        try:
            response = opener.open(request, timeout=12)
        except HTTPError as exc:
            response = exc
        with response:
            status = response.code
            response_body = response.read(80_001).decode("utf-8", errors="replace")
            if _blocked(status, response.headers, response_body):
                stop = f"Tidepool blocked the public dry probe (HTTP {status})."
            elif 400 <= status < 500:
                outcome = "rejected"
            elif status == 200:
                try:
                    parsed = json.loads(response_body)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict) and isinstance(parsed.get("quoteRequest"), dict):
                    response_address = parsed["quoteRequest"].get("refundTo")
                    if isinstance(response_address, str):
                        outcome = "accepted" if response_address == address else "rewritten"
                        if outcome == "rewritten":
                            stop = "Tidepool rewrote refundTo in the dry quote."
                    else:
                        response_address = None
    except (OSError, URLError, TimeoutError) as exc:
        response_body = str(exc)
    return ({
        "fixture": fixture, "refundTo": address, "requestedAt": now.isoformat(),
        "httpStatus": status, "outcome": outcome, "responseRefundTo": response_address,
        "body": response_body[:20_000],
    }, stop)


def _output_path():
    stem = ROOT / "evidence/tidepool/refund-address-probe"
    for attempt in range(1, 4):
        suffix = "" if attempt == 1 else f"-{attempt}"
        path = stem.with_name(stem.name + suffix).with_suffix(".json")
        if not path.exists():
            return path
        results = json.loads(path.read_text(encoding="utf-8"))["results"]
        if len(results) != len(FIXTURES) or any(row["outcome"] != "error" for row in results):
            break
    raise ValueError("The allowed Tidepool probe runs have been completed.")


def main():
    if os.getenv("REFUNDCHECK_OFFLINE") == "1":
        raise ValueError("Сетевые запросы отключены (REFUNDCHECK_OFFLINE=1).")
    path = _output_path()
    addresses = json.loads((ROOT / "examples/fixtures/addresses.json").read_text(encoding="utf-8"))["addresses"]
    template = json.loads((ROOT / "evidence/tidepool/quote.json").read_text(encoding="utf-8"))["quoteRequest"]
    opener = build_opener(NoRedirect())
    results = []
    stop = None
    for fixture in FIXTURES:
        if results:
            time.sleep(2)
        result, stop = _probe(opener, template, fixture, addresses[fixture])
        results.append(result)
        print(f"{fixture}: HTTP {result['httpStatus']}, {result['outcome']}", flush=True)
        if stop:
            break
    if not any(row["httpStatus"] is not None for row in results):
        raise ValueError("Tidepool network unavailable: " + results[-1]["body"])
    with path.open("x", encoding="utf-8") as output:
        json.dump({
            "schema": "refundcheck/tidepool-refund-address-probe/v1",
            "endpoint": ENDPOINT,
            "dryOnly": True,
            "warning": "Fixture addresses use public test keys. Never fund.",
            "results": results,
        }, output, ensure_ascii=False, indent=2)
        output.write("\n")
    if stop:
        raise ValueError(stop)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
