import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from refundcheck import QuoteRejected, check_quote

class SDKTests(unittest.TestCase):
    def setUp(self):
        self.quote = json.loads((ROOT / 'evidence/tidepool/quote.json').read_text())
    def test_passes_valid_signature(self):
        self.assertTrue(check_quote(self.quote, requirements=(), now=datetime(2020,1,1,tzinfo=timezone.utc))['signatureVerified'])
    def test_rejects_expired(self):
        with self.assertRaises(QuoteRejected):
            check_quote(self.quote, requirements=(), now=datetime(2100,1,1,tzinfo=timezone.utc))
    def test_unknown_requirement_fails_closed(self):
        with self.assertRaises(QuoteRejected): check_quote(self.quote, requirements=('mystery',))
    def test_rejected_signature_fails_closed(self):
        with self.assertRaises(QuoteRejected): check_quote({}, requirements=())
