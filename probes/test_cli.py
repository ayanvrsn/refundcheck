import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADDR = 'tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x'


def read(path):
    return json.loads((ROOT / path).read_text())


def cli(*args):
    return subprocess.run([sys.executable, '-B', 'refund_check.py', *args], cwd=ROOT,
                          env={**os.environ, 'REFUNDCHECK_OFFLINE': '1'}, capture_output=True, text=True)


class PreflightCLI(unittest.TestCase):
    def test_version(self):
        result = cli('--version')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), 'RefundCheck 1.1.4')

    def test_spec_matrix(self):
        fixtures = read('examples/fixtures/addresses.json')['addresses']
        providers = read('providers.json')['providers']
        destination = read('evidence/maya/order.json')['destination']
        ua_rejected = providers['tidepool-testnet']['quoteAccepts']['unified']['level'] == 'unsupported'
        tex_rejected = providers['tidepool-testnet']['quoteAccepts']['tex']['level'] == 'unsupported'
        rows = [
            (['--quote','examples/new-unfunded-quote.json'], 1, 'TRANSPARENT_ADDRESS'),
            (['--refund-to',ADDR], 1, 'TRANSPARENT_ADDRESS'),
            (['--provider','maya-regtest','--refund-to',destination], 0, 'SHIELDED_SUPPORTED'),
            (['--provider','maya-regtest','--refund-to',ADDR], 1, 'TRANSPARENT_ADDRESS'),
            (['--provider','maya-mainnet','--refund-to',destination], 1, 'NETWORK_MISMATCH'),
            (['--refund-to', fixtures['ua-test-t-s-o']], 1 if ua_rejected else 2,
             'PROVIDER_REJECTS_ADDRESS' if ua_rejected else 'UA_RECEIVER_CHOICE_UNKNOWN'),
            (['--refund-to', fixtures['ua-test-s-o']], 1 if ua_rejected else 2,
             'PROVIDER_REJECTS_ADDRESS' if ua_rejected else 'PROVIDER_CAPABILITY_UNKNOWN'),
            (['--provider','maya-mainnet','--refund-to',fixtures['ua-main-t-s-o']], 2, 'UA_RECEIVER_CHOICE_UNKNOWN'),
            (['--refund-to', fixtures['tex-test']], 1, 'PROVIDER_REJECTS_ADDRESS' if tex_rejected else 'TEX_ADDRESS'),
            (['--refund-to', fixtures['sprout-test']], 1, 'SPROUT_ADDRESS'),
            (['--refund-to', fixtures['ua-test-mu']], 2, 'UNSUPPORTED_ADDRESS'),
            (['--refund-to','garbage'], 2, 'UNSUPPORTED_ADDRESS'),
        ]
        for args, code, label in rows:
            with self.subTest(label=label):
                result = cli('preflight', *args, '--require', 'shielded', '--json')
                self.assertEqual(result.returncode, code, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['refundPrivacy']['code'], label)
                self.assertEqual(report['signatureVerified'], '--quote' in args)
                expected = 'risk' if label in ('NETWORK_MISMATCH','SPROUT_ADDRESS') else {0:'yes',1:'no',2:'unknown'}[code]
                self.assertEqual(report['refundPrivacy']['canPromisePrivateRefund'], expected)

    def test_bad_combinations(self):
        rows = [
            (('verify','--refund-to',ADDR),'Для проверки своего заказа выберите preflight или audit.'),
            (('serve','--provider','maya-regtest'),'Для проверки своего заказа выберите preflight или audit.'),
            (('verify','--require','promise'),'--require promise применяется к audit.'),
            (('audit','--refund-to',ADDR),'audit принимает --deposit-address или --replay.'),
            (('preflight',),'Выберите источник котировки.'),
            (('preflight','--refund-to',ADDR,'--require','promise'),'--require promise применяется к audit.'),
        ]
        for args, message in rows:
            with self.subTest(args=args):
                result = cli(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stderr.strip(), 'Проверка не пройдена: '+message)

    def test_order_checks_do_not_load_demo_data(self):
        for args, error in (
            (('preflight', '--dry-example'), 'unrecognized arguments'),
            (('preflight', '--preset', 'transparent-quote'), '--preset применяется к demo.'),
            (('audit',), 'Укажите --deposit-address, --replay или --promise.'),
        ):
            with self.subTest(args=args):
                result = cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn(error, result.stderr)
                self.assertEqual(result.stdout, '')

    def test_original_workflow(self):
        self.assertEqual(cli('verify').returncode, 0)
        self.assertEqual(cli('verify','--case','maya','--require','shielded','--require','received').returncode, 0)
        self.assertEqual(cli('audit','--replay','examples/tidepool-audit.json','--wallet',
                             'evidence/tidepool/wallet-receipt.json','--require','received').returncode, 0)


class PromiseCLI(unittest.TestCase):
    def test_promises_and_replay(self):
        base = ('audit','--replay','examples/tidepool-audit.json','--promise',
                'examples/tidepool-promise.json','--require','received','--require','promise','--json')
        for receipt, code in [((), 2), (('--wallet','evidence/tidepool/wallet-receipt.json'), 0)]:
            with self.subTest(receipt=receipt):
                result = cli(*base, *receipt)
                self.assertEqual(result.returncode, code, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['checks']['promise']['code'], 'PROMISE_WARNING_CONFIRMED')
                beginning = 'Вернулись 0,004 TAZ. '
                self.assertTrue(report['outcomeMessage']['ru'].startswith(beginning + (
                    'Кошелёк подтвердил получение.' if receipt else 'Получение кошельком не подтверждено.')))

    def test_preserve_existing_promise(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'promise.json'
            args = ('preflight','--quote','evidence/tidepool/quote.json','--promise-out',str(target))
            self.assertEqual(cli(*args).returncode, 2)
            original = target.read_bytes()
            result = cli(*args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr.strip(), f'Проверка не пройдена: Файл обещания уже существует: {target}')
            self.assertEqual(target.read_bytes(), original)

    def test_matrix_additional_promise_flags(self):
        rows = [
            (('verify','--promise','x'),'Для проверки своего заказа выберите preflight или audit.'),
            (('serve','--promise-out','x'),'Для проверки своего заказа выберите preflight или audit.'),
            (('audit','--promise-out','x'),'audit принимает --deposit-address или --replay.'),
            (('audit','--provider','maya-mainnet'),'Укажите TXID депозита Zcash mainnet (64 шестнадцатеричных символа).'),
            (('preflight','--promise','x'),'--promise применяется к audit.'),
        ]
        for args, message in rows:
            with self.subTest(args=args):
                result = cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.strip(), 'Проверка не пройдена: ' + message)


class DemoCLI(unittest.TestCase):
    def test_listed_examples_run_offline(self):
        result = cli('demo', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        reports = json.loads(result.stdout)
        self.assertEqual([report['exitCode'] for report in reports.values()], [1, 2, 0, 0])
        self.assertEqual(reports['refund-replay']['checks']['promise']['code'], 'PROMISE_WARNING_CONFIRMED')

    def test_selected_example_retains_policy_exit_code(self):
        result = cli('demo', '--preset', 'transparent-quote', '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['refundPrivacy']['code'], 'TRANSPARENT_ADDRESS')


class FocusedHelpTests(unittest.TestCase):
    def test_help_for_each_command(self):
        for command, option, unrelated in (
            ('preflight', '--promise-out', '--wallet'),
            ('audit', '--wallet', '--quote'),
            ('demo', '--preset', '--deposit-address'),
        ):
            with self.subTest(command=command):
                result = cli(command, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'refundcheck {command} [параметры]', result.stdout)
                self.assertIn('Примеры:', result.stdout)
                self.assertIn(option, result.stdout)
                self.assertNotIn(unrelated, result.stdout)
                self.assertNotRegex(result.stdout, r'\btm[1-9A-HJ-NP-Za-km-z]{33}\b')

    def test_help_uses_user_inputs_and_explicit_demos(self):
        preflight = cli('preflight', '--help').stdout
        self.assertIn('--refund-to "$REFUND_ADDRESS"', preflight)
        self.assertIn('demo --preset transparent-quote', preflight)
        audit = cli('audit', '--help').stdout
        self.assertIn('--deposit-address "$DEPOSIT_ADDRESS"', audit)
        self.assertIn('demo --preset refund-replay', audit)


class AuditAddressTests(unittest.TestCase):
    def test_infers_address_and_checks_recorded_refund(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        import refund_check

        observations = refund_check.saved_request(read('examples/tidepool-audit.json'))
        stdout = StringIO()
        argv = ['refundcheck', 'audit', '--promise', str(ROOT / 'examples/tidepool-promise.json'),
                '--wallet', str(ROOT / 'evidence/tidepool/wallet-receipt.json'),
                '--require', 'received', '--require', 'promise', '--json']
        with patch.object(sys, 'argv', argv), patch.object(refund_check.live, 'fetch', observations), redirect_stdout(stdout):
            self.assertEqual(refund_check.main(), 0)
        report = json.loads(stdout.getvalue())
        self.assertEqual(report['refundZats'], 400000)
        self.assertEqual(report['checks']['promise']['code'], 'PROMISE_WARNING_CONFIRMED')

    def test_explicit_mismatch_rejected_before_request(self):
        result = cli('audit', '--promise', 'examples/tidepool-promise.json', '--deposit-address', ADDR)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Обещание относится к другому заказу.', result.stderr)

    def test_parameters_only_promise_has_no_order(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'promise.json'
            self.assertEqual(cli('preflight', '--refund-to', ADDR, '--promise-out', str(target)).returncode, 0)
            result = cli('audit', '--promise', str(target))
            self.assertEqual(result.returncode, 2)
            self.assertIn('Для audit нужно обещание, созданное по подписанной котировке.', result.stderr)
