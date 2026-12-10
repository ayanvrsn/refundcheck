"""Test promise binding and refund outcomes against recorded Tidepool data."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from probes import promise, tidepool_live as live
from refund_check import saved_request, signed

PROVIDERS_PATH = ROOT / 'providers.json'


def read(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


class PromiseTests(unittest.TestCase):
    def setUp(self):
        os.environ['REFUNDCHECK_OFFLINE'] = '1'
        self.bundle = read('examples/tidepool-audit.json')
        self.address = self.bundle['depositAddress']
        self.wallet = read('evidence/tidepool/wallet-receipt.json')
        self.promise = promise.load_promise(ROOT / 'examples/tidepool-promise.json')

    def audit(self, receipt=None, artifact=True, requirements=('promise',)):
        return live.inspect_order(
            self.address, signed, requirements, receipt, saved_request(self.bundle),
            promise=self.promise if artifact else None,
        )

    def assert_check(self, report, code, state):
        check = report['checks']['promise']
        self.assertEqual(check['code'], code)
        self.assertEqual(check['state'], state)

    def test_creation_with_signed_quote(self):
        quote = read('examples/new-unfunded-quote.json')
        now = datetime.fromisoformat(quote['timestamp'].replace('Z', '+00:00'))
        report = live.preflight(quote, signed, now=now)
        artifact = promise.make_promise(report, quote, PROVIDERS_PATH)
        canonical = json.dumps(quote, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        self.assertEqual(set(artifact), {
            'schema', 'toolVersion', 'createdAt', 'binding', 'provider', 'orderId',
            'depositAddress', 'refundTo', 'quoteSha256', 'signatureVerified',
            'quoteExpiredAtCreation', 'providerStatusAtCreation', 'providersSha256', 'refundPrivacy',
        })
        self.assertEqual(artifact['schema'], 'refundcheck/promise/v1')
        self.assertEqual(artifact['toolVersion'], '1.1.4')
        self.assertEqual(datetime.fromisoformat(artifact['createdAt']).utcoffset(), timedelta(0))
        self.assertEqual(artifact['quoteSha256'], sha256(canonical).hexdigest())
        self.assertEqual(artifact['providersSha256'], sha256(PROVIDERS_PATH.read_bytes()).hexdigest())
        self.assertEqual(artifact['binding'], 'signed-quote')
        self.assertEqual(artifact['orderId'], quote['correlationId'])
        self.assertEqual(artifact['depositAddress'], quote['quote']['depositAddress'])
        self.assertEqual(artifact['refundTo'], quote['quoteRequest']['refundTo'])
        self.assertIs(artifact['signatureVerified'], True)
        self.assertIs(artifact['quoteExpiredAtCreation'], False)
        self.assertIsNone(artifact['providerStatusAtCreation'])
        self.assertEqual(artifact['refundPrivacy'], report['refundPrivacy'])

    def test_creation_with_parameters(self):
        report = live.preflight_parameters(self.address, 'tidepool-testnet')
        artifact = promise.make_promise(report, None, PROVIDERS_PATH)
        self.assertEqual(artifact['binding'], 'parameters-only')
        self.assertIs(artifact['signatureVerified'], False)
        for key in ('orderId', 'depositAddress', 'quoteSha256', 'quoteExpiredAtCreation', 'providerStatusAtCreation'):
            self.assertIsNone(artifact[key], key)

    def test_write_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'promise.json'
            promise.write_promise(self.promise, path)
            original = path.read_bytes()
            self.assertEqual(original.decode('utf-8'), json.dumps(self.promise, ensure_ascii=False, indent=2) + '\n')
            with self.assertRaises(FileExistsError):
                promise.write_promise({'schema': 'other'}, path)
            self.assertEqual(path.read_bytes(), original)

    def test_load_rejects_missing_key_or_unknown_schema(self):
        missing = dict(self.promise)
        del missing['refundPrivacy']
        with tempfile.TemporaryDirectory() as directory:
            for payload in (missing, {**self.promise, 'schema': 'other'}):
                with self.subTest(payload=payload.get('schema')):
                    path = Path(directory) / 'promise.json'
                    path.write_text(json.dumps(payload), encoding='utf-8')
                    with self.assertRaises(ValueError):
                        promise.load_promise(path)

    def test_recorded_warning_is_confirmed(self):
        self.assert_check(self.audit(self.wallet), 'PROMISE_WARNING_CONFIRMED', 'pass')

    def test_inconsistent_verdict_is_rejected(self):
        for field, value in (
            ('canPromisePrivateRefund', 'yes'), ('code', 'SHIELDED_SUPPORTED'), ('refundTo', self.address),
        ):
            with self.subTest(field=field):
                original = self.promise['refundPrivacy'][field]
                self.promise['refundPrivacy'][field] = value
                report = self.audit(self.wallet)
                self.promise['refundPrivacy'][field] = original
                self.assert_check(report, 'PROMISE_VERDICT_MISMATCH', 'fail')
                self.assertEqual(report['exitCode'], 1)

    def test_promise_requires_verified_signature(self):
        self.promise['signatureVerified'] = False
        with self.assertRaisesRegex(ValueError, 'проверенная подпись'):
            self.audit()

    def test_quote_mismatch_precedes_registry_notice(self):
        self.promise['quoteSha256'] = '0' * 64
        self.promise['providersSha256'] = '0' * 64
        report = self.audit()
        self.assert_check(report, 'PROMISE_QUOTE_MISMATCH', 'fail')
        self.assertNotIn('Реестр провайдеров изменился после выдачи обещания.', report.get('notice', ''))

    def test_refund_to_mismatch(self):
        self.promise['refundTo'] = self.address
        self.assert_check(self.audit(), 'PROMISE_QUOTE_MISMATCH', 'fail')

    def test_wrong_order_is_rejected(self):
        self.promise['orderId'] = 'wrong'
        with self.assertRaisesRegex(ValueError, r'^Обещание относится к другому заказу\.$'):
            self.audit()

    def test_parameters_only_is_rejected(self):
        self.promise['binding'] = 'parameters-only'
        with self.assertRaisesRegex(ValueError, r'^Для audit нужно обещание, созданное по подписанной котировке\.$'):
            self.audit()

    def test_wrong_provider_is_rejected(self):
        self.promise['provider'] = 'maya-regtest'
        with self.assertRaisesRegex(ValueError, r'^Обещание выдано для другого провайдера\.$'):
            self.audit()

    def test_pending_order(self):
        status = self.bundle['observations'][live.BASE + '/v0/status?depositAddress=' + self.address]
        status['status'] = 'PENDING_DEPOSIT'
        report = self.audit(self.wallet)
        self.assertFalse(report['confirmedRefund'])
        self.assert_check(report, 'PROMISE_PENDING', 'unknown')
        self.assertEqual(report['exitCode'], 2)

    def test_registry_mismatch_adds_notice(self):
        self.promise['providersSha256'] = '0' * 64
        report = self.audit()
        self.assert_check(report, 'PROMISE_REGISTRY_CHANGED', 'unknown')
        self.assertIn('Реестр провайдеров изменился после выдачи обещания.', report['notice'])

    def test_missing_promise(self):
        self.assert_check(self.audit(artifact=False), 'PROMISE_MISSING', 'unknown')

    def test_outcome_message_with_and_without_wallet(self):
        public = 'В блокчейне видны адрес и сумма выхода.'
        for receipt, wallet_message in (
            (self.wallet, 'Кошелёк подтвердил получение.'),
            (None, 'Получение кошельком не подтверждено.'),
        ):
            with self.subTest(receipt=receipt is not None):
                report = self.audit(receipt)
                self.assertEqual(report['outcomeMessage']['ru'], f'Вернулись 0,004 TAZ. {wallet_message} {public}')


class SyntheticShieldedAuditTests(unittest.TestCase):
    def setUp(self):
        import json
        import os
        from refund_check import saved_request
        from probes import tidepool_live as live

        os.environ["REFUNDCHECK_OFFLINE"] = "1"
        self.live = live
        # synthetic: replacements alter only the in-memory quote and chain response.
        # The verifier is a stub because the altered response has no genuine signature.
        bundle = json.loads((ROOT / "examples/tidepool-audit.json").read_bytes())
        self.address = bundle["depositAddress"]
        self.get = saved_request(bundle)
        self.status = live.status_for(self.address, self.get)
        self.quote = self.status["quoteResponse"]
        self.txid = live.refund_hash(self.status)
        self.chain = self.get(live.SCAN + self.txid)
        self.chain["outputs"] = []
        self.fixtures = json.loads((ROOT / "examples/fixtures/addresses.json").read_bytes())["addresses"]
        self.quote["quoteRequest"]["refundTo"] = self.fixtures["sapling-test"]

    def audit(self, promise_data=None):
        return self.live.inspect_order(
            self.address, lambda _: None, ("shielded", "received", "promise"),
            get=self.get, promise=promise_data,
        )

    def test_confirmed_shielded_candidate_needs_wallet(self):
        for name, count, balance in (
            ("sapling-test", "saplingOutputCount", "valueBalanceSaplingZat"),
            ("ua-test-o", "orchardActions", "valueBalanceOrchardZat"),
        ):
            with self.subTest(pool=name):
                self.quote["quoteRequest"]["refundTo"] = self.fixtures[name]
                self.chain[count] = 1
                self.chain[balance] = -400000
                result = self.audit()
                self.chain[count] = 0
                self.chain[balance] = 0
                self.assertEqual(result["actualPool"], "shielded-candidate")
                self.assertEqual(result["refundTxid"], self.txid)
                self.assertEqual(result["exitCode"], 2)
                self.assertFalse(result["confirmedRefund"])
                self.assertNotIn("outcomeMessage", result)
                self.assertEqual(result["checks"]["shielded"]["state"], "unknown")
                self.assertEqual(result["checks"]["received"]["state"], "unknown")
                self.assertEqual(result["checks"]["promise"]["code"], "PROMISE_MISSING")

    def test_shielded_count_alone_is_not_enough(self):
        self.chain.update(saplingOutputCount=1, valueBalanceSaplingZat=-1)
        self.assertNotIn("actualPool", self.audit())

    def test_orphaned_transaction_is_not_candidate(self):
        self.chain.update(isCanonical=False, saplingOutputCount=1)
        result = self.audit()
        self.assertNotIn("actualPool", result)
        self.assertFalse(result["confirmedRefund"])
        self.assertEqual(result["exitCode"], 2)

    def test_public_output_for_unified_receiver_is_not_candidate(self):
        self.quote["quoteRequest"]["refundTo"] = self.fixtures["ua-test-t-s-o"]
        self.chain.update(saplingOutputCount=1, outputs=[{"address": self.fixtures["t-test-p2pkh"]}])
        self.assertNotIn("actualPool", self.audit())

    def test_candidate_does_not_override_wrong_promise(self):
        from probes.promise import make_promise

        preflight = self.live.preflight(self.quote, lambda _: None, status=self.status)
        promise_data = make_promise(preflight, self.quote, self.live.PROVIDERS_PATH)
        promise_data["quoteSha256"] = "0" * 64
        self.chain.update(saplingOutputCount=1, valueBalanceSaplingZat=-400000)
        result = self.audit(promise_data)
        self.assertEqual(result["actualPool"], "shielded-candidate")
        self.assertEqual(result["checks"]["promise"]["code"], "PROMISE_QUOTE_MISMATCH")
        self.assertEqual(result["exitCode"], 1)
