"""Exercise the local RefundCheck API with the network adapters disabled."""
import http.client
import json
import os
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from probes import refund_privacy
from refund_check import build_server, comparison, shielded


class ServerTests(unittest.TestCase):
    def setUp(self):
        os.environ['REFUNDCHECK_OFFLINE'] = '1'
        self.server = build_server(ROOT / 'evidence', 0)
        self.worker = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.worker.join()
        self.server.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=15)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def post(self, payload, path="/api/check", **headers):
        status, _, body = self.request(
            'POST', path, json.dumps(payload).encode('utf-8'),
            {'Content-Type': 'application/json', **headers},
        )
        return status, json.loads(body)

    def test_presets(self):
        registry = refund_privacy.load_providers(ROOT / 'providers.json')
        expected_provider = (
            'maya-mainnet' if registry['tidepool-testnet']['quoteAccepts']['unified']['level']
            == 'unsupported' else 'tidepool-testnet'
        )
        expected = {
            'transparent-quote': 'TRANSPARENT_ADDRESS',
            'refund-replay': 'TRANSPARENT_ADDRESS',
            'multi-receiver-ua': 'UA_RECEIVER_CHOICE_UNKNOWN',
            'maya-sapling': 'SHIELDED_SUPPORTED',
        }
        for preset, code in expected.items():
            with self.subTest(preset=preset):
                status, report = self.post({'preset': preset}, '/api/demo')
                self.assertEqual(status, 200, report)
                self.assertEqual(report['refundPrivacy']['code'], code)
                if preset == 'refund-replay':
                    self.assertEqual(report['checks']['promise']['code'], 'PROMISE_WARNING_CONFIRMED')
                if preset == 'multi-receiver-ua':
                    self.assertEqual(report['provider'], expected_provider)

    def test_maya_replay_checks_recorded_evidence_for_each_policy(self):
        with patch('refund_check.shielded', wraps=shielded) as verify:
            for required in (False, True):
                status, report = self.post({'requireProviderPrivate': required}, '/api/demo/maya')
                self.assertEqual(status, 200, report)
                self.assertIs(report['received'], True)
                self.assertIs(report['shielded'], True)
                self.assertIs(report['providerPrivate'], False)
                self.assertIs(report['passed'], not required)
                order = json.loads((ROOT / 'evidence/maya/order.json').read_bytes())
                self.assertEqual(report['refundTxid'], order['outboundTxid'])
                self.assertEqual(report['zats'], order['refundAmountZat'])
            self.assertEqual(verify.call_count, 2)
            verify.assert_called_with(ROOT / 'evidence/maya', adjust_receipt=False)

    def test_maya_replay_rejects_adjusted_receipt_and_restores_original(self):
        receipt = ROOT / 'evidence/maya/wallet-and-observer.json'
        before = receipt.read_bytes()
        request = {'requireProviderPrivate': False, 'adjustReceipt': False}
        original = self.post(request, '/api/demo/maya')
        self.assertEqual(original[0], 200)
        self.assertEqual(self.post({**request, 'adjustReceipt': True}, '/api/demo/maya'), (
            422, {'error': 'Wallet did not decrypt the expected amount'},
        ))
        self.assertEqual(self.post(request, '/api/demo/maya'), original)
        self.assertEqual(receipt.read_bytes(), before)

    def test_maya_replay_rejects_order_fields_and_requires_boolean(self):
        for payload in ({}, {'requireProviderPrivate': 1}, {'requireProviderPrivate': True, 'receipt': {}}):
            with self.subTest(payload=payload):
                self.assertEqual(self.post(payload, '/api/demo/maya')[0], 422)

    def test_refund_desk_three_outcomes_and_redacted_handoff(self):
        expected = {
            'missing': ('receipt_unverified', 'request_wallet_receipt', 'not_provided'),
            'recorded': ('receipt_confirmed', 'resolve_receipt_inquiry', 'confirmed'),
            'mismatch': ('receipt_mismatch', 'reconcile_receipt_amount', 'amount_mismatch'),
        }
        for state, (outcome, action, wallet) in expected.items():
            with self.subTest(state=state):
                options = {'receipt': state, 'requireProviderPrivate': False}
                code, soft = self.post(options, '/api/demo/refund-desk')
                hard_code, strict = self.post({**options, 'requireProviderPrivate': True}, '/api/demo/refund-desk')
                self.assertEqual((code, hard_code), (200, 200))
                self.assertEqual(set(soft), {
                    'schema', 'source', 'case', 'outcome', 'nextAction', 'evidence',
                    'providerConfidentiality', 'requireProviderPrivacy', 'privacyPolicyPassed',
                })
                self.assertEqual(soft['source'], 'recorded-regtest')
                self.assertEqual((soft['outcome'], soft['nextAction']), (outcome, action))
                self.assertEqual(strict['outcome'], outcome)
                self.assertEqual(strict['nextAction'], action)
                self.assertEqual(strict['evidence'], soft['evidence'])
                self.assertEqual(soft['evidence'], {
                    'provider': 'reported', 'chain': 'recorded_shielded_output', 'wallet': wallet,
                })
                self.assertEqual(soft['providerConfidentiality'], 'disclosed')
                self.assertIs(soft['privacyPolicyPassed'], True if state == 'recorded' else None)
                self.assertIs(strict['privacyPolicyPassed'], False if state == 'recorded' else None)
                # The API returns only fixed reason/status values, not user-specific evidence.
                self.assertNotRegex(json.dumps(strict), r'[0-9a-f]{64}')
                self.assertNotIn('zats', strict)

    def test_refund_desk_invalid_selection_does_not_return_a_decision(self):
        for payload in ({'receipt': 'arbitrary', 'requireProviderPrivate': False},
                        {'receipt': [], 'requireProviderPrivate': False},
                        {'receipt': 'recorded', 'requireProviderPrivate': 1},
                        {'receipt': 'missing', 'requireProviderPrivate': True, 'txid': 'ignored'}):
            code, msg = self.post(payload, '/api/demo/refund-desk')
            self.assertEqual(code, 422)
            self.assertEqual(set(msg), {'error'})

    def test_refund_desk_import_routes_cases_without_confirming_receipt_or_privacy(self):
        base = {'schema': 'refundcheck.support-case.v1', 'providerStatus': 'reported_sent',
                'expectedZat': 100000003, 'walletReceivedZat': 99301211}
        rows = (
            ({}, 'receipt_mismatch', 'reconcile_receipt_amount', 'amount_mismatch'),
            ({'walletReceivedZat': None}, 'receipt_unverified', 'request_wallet_receipt', 'not_provided'),
            ({'walletReceivedZat': 100000003}, 'receipt_amounts_consistent',
             'verify_receipt_in_wallet', 'amount_consistent_unverified'),
            ({'expectedZat': None}, 'provider_amount_unverified', 'request_provider_amount',
             'amount_entered_unverified'),
            ({'providerStatus': 'pending'}, 'provider_status_unverified', 'verify_provider_status',
             'amount_entered_unverified'),
            ({'providerStatus': 'unknown', 'expectedZat': None, 'walletReceivedZat': None},
             'provider_status_unverified', 'verify_provider_status', 'not_provided'),
        )
        with patch('refund_check.run_check', side_effect=AssertionError('Unexpected live adapter')):
            for changes, outcome, action, wallet in rows:
                with self.subTest(changes=changes):
                    inputs = {**base, **changes}
                    status, report = self.post(inputs, '/api/refund-desk/import')
                    self.assertEqual(status, 200, report)
                    self.assertEqual(report, {
                        'schema': 'refundcheck.support-handoff.v1',
                        'source': 'operator-imported', 'outcome': outcome, 'nextAction': action,
                        'evidence': {'provider': inputs['providerStatus'], 'chain': 'not_checked', 'wallet': wallet},
                        'providerConfidentiality': 'not_established',
                        'requireProviderPrivacy': None, 'privacyPolicyPassed': None,
                    })

    def test_refund_desk_import_rejects_unsupported_malformed_and_oversized_input(self):
        base = {'schema': 'refundcheck.support-case.v1', 'providerStatus': 'reported_sent',
                'expectedZat': 2500000, 'walletReceivedZat': 2350000}
        variants = (
            [],
            {**base, 'schema': 'refundcheck.support-case.v2'},
            {**base, 'providerStatus': 'paid'},
            {**base, 'walletReceivedZat': '2350000'},
            {**base, 'walletReceivedZat': False},
            {**base, 'expectedZat': 0},
            {**base, 'expectedZat': -1},
            {**base, 'expectedZat': 1.25},
            {**base, 'expectedZat': 2100000000000001},
            {**base, 'expectedZat': float('inf')},
            {**base, 'memo': 'DO NOT RETURN THIS VALUE'},
            {key: value for key, value in base.items() if key != 'walletReceivedZat'},
        )
        malformed = (b'{', b'{\xff}', b'[]' + b' ' * 2048, b'',
                     json.dumps(base).encode()[:-1] + b', "expectedZat": 99}')
        path = '/api/refund-desk/import'
        for body in (*[json.dumps(v).encode() for v in variants], *malformed):
            with self.subTest(body_length=len(body)):
                status, _, response = self.request('POST', path, body, {'Content-Type': 'application/json'})
                self.assertEqual(status, 422, response)
                self.assertEqual(set(json.loads(response)), {'error'})
                self.assertNotIn(b'DO NOT RETURN THIS VALUE', response)

    def test_refund_desk_synthetic_case_is_distinct_and_editable(self):
        code, headers, raw = self.request('GET', '/examples/refund-desk-synthetic.json')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        case = json.loads(raw)
        self.assertEqual(case['expectedZat'] - case['walletReceivedZat'], 150000)
        self.assertNotEqual(case['expectedZat'], json.loads((ROOT / 'evidence/maya/order.json').read_bytes())
                            ['refundAmountZat'])
        code, _, raw = self.request('GET', '/api/demo/refund-desk-synthetic')
        self.assertEqual(code, 200)
        synthetic = json.loads(raw)
        self.assertEqual(synthetic['source'], 'synthetic-example')
        self.assertEqual(synthetic['nextAction'], 'reconcile_receipt_amount')
        code, imported = self.post(case, '/api/refund-desk/import')
        self.assertEqual(code, 200)
        self.assertEqual({**synthetic, 'source': 'operator-imported'}, imported)
        code, edited = self.post({**case, 'walletReceivedZat': case['expectedZat']}, '/api/refund-desk/import')
        self.assertEqual(code, 200)
        self.assertEqual(edited['nextAction'], 'verify_receipt_in_wallet')

    def test_parameters(self):
        status, report = self.post({
            'stage': 'preflight',
            'source': 'parameters',
            'provider': 'tidepool-testnet',
            'refundTo': 'tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x',
            'requirements': ['shielded'],
        })
        self.assertEqual(status, 200, report)
        self.assertEqual(report['refundPrivacy']['code'], 'TRANSPARENT_ADDRESS')
        self.assertIs(report['signatureVerified'], False)

    def test_api_does_not_substitute_demo_data_for_order_inputs(self):
        for payload, error in (
            ({'preset': 'transparent-quote'}, 'Для примеров используйте /api/demo.'),
            ({'stage': 'preflight', 'source': 'example'}, 'Выберите источник котировки.'),
            ({'stage': 'preflight', 'source': 'address'}, 'Введите прозрачный депозитный адрес'),
            ({'stage': 'preflight', 'source': 'file'}, 'Ожидается объект JSON.'),
            ({'stage': 'preflight', 'source': 'parameters', 'refundTo': ''}, 'Укажите адрес возврата.'),
            ({'stage': 'refund'}, 'Введите прозрачный депозитный адрес'),
        ):
            with self.subTest(payload=payload):
                status, report = self.post(payload)
                self.assertEqual(status, 422, report)
                self.assertIn(error, report['error'])

    def test_demo_rejects_order_fields(self):
        status, report = self.post({'preset': 'refund-replay', 'stage': 'refund'}, '/api/demo')
        self.assertEqual(status, 422, report)
        self.assertEqual(report['error'], 'Укажите только имя примера.')

    def test_unknown_preset(self):
        self.assertEqual(self.post({'preset': 'invalid'}, '/api/demo'), (422, {'error': 'Неизвестный сценарий.'}))

    def test_external_origin(self):
        status, _ = self.post({'preset': 'transparent-quote'}, '/api/demo', Origin='http://evil.example')
        self.assertEqual(status, 403)

    def test_cross_site(self):
        status, _ = self.post({'preset': 'transparent-quote'}, '/api/demo', **{'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(status, 403)

    def test_request_exceeding_size_limit(self):
        # The size limit applies to the header, before the server reads the body.
        status, _, body = self.request(
            'POST', '/api/check', headers={
                'Content-Type': 'application/json',
                'Content-Length': '400001',
            },
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)['error'], 'Размер запроса превышает лимит или запрос пуст.')

    def test_evidence_path_traversal_is_rejected(self):
        for path in ('/evidence/../refund_check.py', '/evidence/tidepool/../../providers.json'):
            with self.subTest(path=path):
                status, _, _ = self.request('GET', path)
                self.assertEqual(status, 404)

    def test_index(self):
        status, headers, _ = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), 'text/html')
        self.assertEqual(headers['X-Frame-Options'], 'DENY')
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])

    def test_get_requires_local_origin(self):
        for headers in (
            {'Host': 'example.com'}, {'Origin': 'https://example.com'}, {'Sec-Fetch-Site': 'cross-site'},
        ):
            with self.subTest(headers=headers):
                status, _, _ = self.request('GET', '/', headers=headers)
                self.assertEqual(status, 403)

    def test_historical_evidence_and_cached_comparison(self):
        status, _, body = self.request('GET', '/evidence/maya-historical.json')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), json.loads((ROOT / 'evidence/maya-historical.json').read_bytes()))
        with patch('refund_check.comparison', wraps=comparison) as compare:
            first, _, a = self.request('GET', '/api/comparison')
            second, _, b = self.request('GET', '/api/comparison')
        self.assertEqual((first, second), (200, 200))
        self.assertEqual(a, b)
        compare.assert_called_once()

    def test_refund_deposit_address_from_promise(self):
        promise = json.loads((ROOT / 'examples/tidepool-promise.json').read_bytes())
        status, body = self.post({'stage': 'refund', 'promise': promise})
        self.assertEqual(status, 422)
        self.assertIn('REFUNDCHECK_OFFLINE=1', body['error'])
