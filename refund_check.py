"""Check Zcash refund terms before deposit, audit Tidepool refunds, or replay recorded evidence."""
import argparse
from base64 import b64encode
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BufferedReader, RawIOBase
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

from probes import maya_gate, maya_live, tidepool_gate, tidepool_live as live
from probes.refund_privacy import load_providers
from probes import promise as promised
from probes.promise import TOOL_VERSION

ROOT = Path(__file__).resolve().parent
PROVIDERS = ROOT / "providers.json"
PRESETS = ("transparent-quote", "multi-receiver-ua", "maya-sapling", "refund-replay")
DESK_IMPORT_PATH = '/api/refund-desk/import'
DESK_SYNTHETIC_PATH = '/examples/refund-desk-synthetic.json'
DESK_SYNTHETIC_DEMO_PATH = '/api/demo/refund-desk-synthetic'
DESK_CASE_LIMIT = 2048
ZEC_SUPPLY_ZAT = 21_000_000 * 100_000_000


def load(directory, name):
    return json.loads((directory / (name + ".json")).read_bytes())


def require(value, message):
    if not value:
        raise ValueError(message)


def signed(quote):
    for node in (os.getenv("REFUND_NODE"), shutil.which("node")):
        if not node or not Path(node).is_file():
            continue
        try:
            result = subprocess.run([node, str(ROOT / "probes/verify_quote.mjs"), '-'],
                                    input=json.dumps(quote).encode(), capture_output=True, timeout=10)
        except OSError:
            continue
        if result.returncode < 0:
            continue
        require(result.returncode == 0, "Недействительная подпись котировки Tidepool")
        return
    raise RuntimeError("Для проверки подписи Tidepool нужен Node.js; задайте REFUND_NODE")


def transparent(directory):
    quote, status, deposit, tx, wallet = [load(directory, n) for n in
        ("quote", "status", "observer-deposit", "observer-refund", "wallet-receipt")]
    signed(quote)
    result = tidepool_gate.check(quote, status, deposit, tx, wallet)
    compact = load(directory, "compact-refund")
    require(compact["compactTxidInBlock"] is True and compact["network"] == "zcash-testnet"
            and compact["txid"] == tx["txid"] and compact["blockHash"] == tx["blockHash"]
            and compact["outputIndex"] == result["vout"] and compact["outputZats"] == result["refund_zat"]
            and compact["decodedTransparentAddress"] == wallet["address"], "Не совпали данные второго наблюдателя")
    return dict(provider="Tidepool", network="Zcash Testnet", version="Public testnet relayer",
                orderId=result["order"], depositTxid=deposit["txid"], refundTxid=tx["txid"],
                zats=result["refund_zat"], pool="transparent", height=result["height"],
                confirmations=int(wallet["confirmations"]), transparentOutputs=int(tx["outputCount"]),
                publicPoolDeltaZat=0, providerDisclosesRecipient=True, providerDisclosesAmount=True,
                reason=status["swapDetails"]["refundReason"], receiverAddress=wallet["address"],
                openOutputs=[{"n":o["vout_index"],"zats":int(o["value"]),"address":o["address"]} for o in tx["outputs"]],
                recipientConfirmed=True, providerSource="/evidence/tidepool/status.json",
                chainSource="/evidence/tidepool/observer-refund.json", walletSource="/evidence/tidepool/wallet-receipt.json",
                liveProvider="https://www.usetidepool.tech/v0/status?depositAddress=" + quote["quote"]["depositAddress"],
                liveChain="https://api.testnet.cipherscan.app/api/tx/" + tx["txid"])


def shielded(directory, *, adjust_receipt=False):
    order, status, wallet, tx, event = [load(directory, n) for n in
        ("order", "maya-status", "wallet-and-observer", "observer-refund", "maya-refund-event")]
    if adjust_receipt:
        wallet = {**wallet, "received_zat": wallet["received_zat"] + 1}
    result = maya_gate.check(status, order["inboundTxid"], order["destination"], wallet)
    require(result["refund_txid"] == order["outboundTxid"] and result["received_zat"] == order["refundAmountZat"],
            "Параметры запуска расходятся с возвратом MAYA")
    require(hashlib.sha256((directory / "maya-status.json").read_bytes()).hexdigest() == order["rawProviderSha256"],
            "Снимок ответа MAYA изменён относительно записи запуска")
    require(event["type"] == "refund" and event["attributes"]["id"].lower() == result["deposit_txid"]
            and event["attributes"]["memo"] == status["tx"]["memo"], "Нет связанного события отмены MAYA")
    require(tx["txid"] == result["refund_txid"] and tx["blockHash"] == wallet["block_hash"]
            and tx["height"] == wallet["height"] and tx["confirmations"] >= 1 and tx["saplingOutputs"] > 0
            and tx["network"] == "zcash-regtest" and tx["saplingValueBalanceZat"] == wallet["public_sapling_balance_zat"],
            "Локальная квитанция не совпадает с независимым блоком Zcash")
    observed_outputs = [
        {"n": item["n"], "valueZat": item["valueZat"], "addresses": item["scriptPubKey"]["addresses"]}
        for item in wallet["vout_details"]
    ]
    require(tx["outputs"] == observed_outputs and len(observed_outputs) == wallet["transparent_outputs"],
            "Открытые выходы в узле и квитанции кошелька расходятся")
    return dict(provider="MAYAChain", network="Zcash regtest / MAYA mocknet", version=order["releaseTag"],
                orderId=result["deposit_txid"], depositTxid=result["deposit_txid"], refundTxid=result["refund_txid"],
                zats=result["received_zat"], pool="sapling", height=tx["height"], confirmations=wallet["confirmations"],
                transparentOutputs=len(tx["outputs"]), publicPoolDeltaZat=-tx["saplingValueBalanceZat"],
                providerDisclosesRecipient=True, providerDisclosesAmount=True, recipientConfirmed=True,
                reason=event["attributes"]["reason"], receiverAddress=order["destination"],
                openOutputs=[{"n":o["n"],"zats":o["valueZat"],"address":", ".join(o["addresses"])} for o in tx["outputs"]],
                providerSource="/evidence/maya/maya-status.json", chainSource="/evidence/maya/observer-refund.json",
                walletSource="/evidence/maya/wallet-and-observer.json")


def comparison(evidence):
    return {"checkedAt": datetime.now(timezone.utc).isoformat(), "cases": [
        transparent(evidence / "tidepool"), shielded(evidence / "maya")]}


def replay_maya(evidence, payload):
    require('requireProviderPrivate' in payload and payload.keys() <= {'requireProviderPrivate', 'adjustReceipt'}
            and all(type(value) is bool for value in payload.values()),
            'Укажите, требуется ли конфиденциальность у провайдера.')
    case = shielded(evidence / 'maya', adjust_receipt=payload.get('adjustReceipt', False))
    received = case['recipientConfirmed']
    shielded_return = case['pool'] == 'sapling'
    provider_private = not (case['providerDisclosesRecipient'] or case['providerDisclosesAmount'])
    return {
        'refundTxid': case['refundTxid'],
        'zats': case['zats'],
        'received': received,
        'shielded': shielded_return,
        'providerPrivate': provider_private,
        'requireProviderPrivate': payload['requireProviderPrivate'],
        'passed': received and shielded_return and (provider_private or not payload['requireProviderPrivate']),
    }


def refund_desk(evidence, payload):
    """Recorded support workflow; check public records separately from wallet receipt."""
    require(payload.keys() == {'receipt', 'requireProviderPrivate'}
            and isinstance(payload['receipt'], str)
            and payload['receipt'] in ('missing', 'recorded', 'mismatch')
            and type(payload['requireProviderPrivate']) is bool, 'Invalid Refund Desk demo options')
    mode, strict = payload['receipt'], payload['requireProviderPrivate']
    folder = evidence / 'maya'
    order = load(folder, 'order')
    status = load(folder, 'maya-status')
    event = load(folder, 'maya-refund-event')
    observed = load(folder, 'observer-refund')
    require(hashlib.sha256((folder / 'maya-status.json').read_bytes()).hexdigest()
            == order['rawProviderSha256'], 'Recorded provider evidence changed')
    inbound, outbound = order['inboundTxid'].lower(), order['outboundTxid'].lower()
    items = [i for i in status['out_txs'] if i.get('chain') == 'ZEC'
             and i.get('id', '').lower() == outbound
             and i.get('memo', '').upper().split(':')[:2] == ['REFUND', inbound.upper()]]
    require(len(items) == 1 and status['tx']['id'].lower() == inbound
            and status['stages']['outbound_signed']['completed'] is True
            and event['type'] == 'refund' and event['attributes']['id'].lower() == inbound
            and event['attributes']['memo'] == status['tx']['memo'], 'Recorded provider refund could not be verified')
    require(observed['network'] == 'zcash-regtest' and observed['txid'].lower() == outbound
            and observed['confirmations'] >= 1 and observed['saplingOutputs'] > 0,
            'Recorded network observation could not be verified')
    disclosed = (bool(items[0].get('to_address')) and
                 any(coin.get('asset') == 'ZEC.ZEC' and coin.get('amount') for coin in items[0]['coins']))
    result = None
    if mode != 'missing':
        try:
            result = replay_maya(evidence, {'requireProviderPrivate': strict,
                                           'adjustReceipt': mode == 'mismatch'})
        except ValueError as exc:
            if mode != 'mismatch' or str(exc) != 'Wallet did not decrypt the expected amount':
                raise
    if result is not None:
        require(mode == 'recorded' and result['received'] is True and result['refundTxid'].lower() == outbound,
                'Recorded wallet receipt could not be verified')
    outcome, next_action = {
        'missing': ('receipt_unverified', 'request_wallet_receipt'),
        'recorded': ('receipt_confirmed', 'resolve_receipt_inquiry'),
        'mismatch': ('receipt_mismatch', 'reconcile_receipt_amount'),
    }[mode]
    return {
        'schema': 'refundcheck.support-handoff.v1',
        'source': 'recorded-regtest',
        'case': 'maya-recorded-refund',
        'outcome': outcome,
        'nextAction': next_action,
        'evidence': {'provider': 'reported', 'chain': 'recorded_shielded_output',
                     'wallet': {'missing': 'not_provided', 'recorded': 'confirmed', 'mismatch': 'amount_mismatch'}[mode]},
        'providerConfidentiality': 'disclosed' if disclosed else 'not_established',
        'requireProviderPrivacy': strict,
        'privacyPolicyPassed': result['passed'] if result is not None else None,
    }


class DeskCaseSyntaxError(ValueError):
    """This path returns only fixed parser diagnostics, never case data."""


def desk_case_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DeskCaseSyntaxError('Case JSON must not contain duplicate fields.')
        result[key] = value
    return result


def desk_case_constant(_value):
    raise DeskCaseSyntaxError('Invalid numeric value in case JSON.')


def read_desk_case(raw):
    require(0 < len(raw) <= DESK_CASE_LIMIT, 'Case JSON must be between 1 and 2,048 bytes.')
    try:
        case = json.loads(raw.decode('utf-8'), object_pairs_hook=desk_case_object,
                          parse_constant=desk_case_constant)
    except DeskCaseSyntaxError:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise ValueError('Use one valid UTF-8 JSON object.') from None
    require(isinstance(case, dict) and case.keys() == {'schema', 'providerStatus', 'expectedZat', 'walletReceivedZat'},
            'Expected exactly schema, providerStatus, expectedZat, and walletReceivedZat.')
    require(case['schema'] == 'refundcheck.support-case.v1', 'Unsupported case schema version.')
    require(case['providerStatus'] in ('reported_sent', 'pending', 'unknown'),
            'providerStatus must be reported_sent, pending, or unknown.')
    for name in ('expectedZat', 'walletReceivedZat'):
        amount = case[name]
        require(amount is None or (type(amount) is int and 0 < amount <= ZEC_SUPPLY_ZAT),
                f'{name} must be null or a positive integer in zatoshi (at most 2100000000000000).')
    return case


def review_desk_case(raw, *, synthetic=False):
    """Triage operator observations only; do not verify a receipt or contact any source."""
    case = read_desk_case(raw)
    status, expected, observed = case['providerStatus'], case['expectedZat'], case['walletReceivedZat']
    wallet = 'not_provided' if observed is None else 'amount_entered_unverified'
    if status != 'reported_sent':
        outcome, action = 'provider_status_unverified', 'verify_provider_status'
    elif expected is None:
        outcome, action = 'provider_amount_unverified', 'request_provider_amount'
    elif observed is None:
        outcome, action = 'receipt_unverified', 'request_wallet_receipt'
    elif expected != observed:
        wallet = 'amount_mismatch'
        outcome, action = 'receipt_mismatch', 'reconcile_receipt_amount'
    else:
        wallet = 'amount_consistent_unverified'
        outcome, action = 'receipt_amounts_consistent', 'verify_receipt_in_wallet'
    return {
        'schema': 'refundcheck.support-handoff.v1',
        'source': 'synthetic-example' if synthetic else 'operator-imported',
        'outcome': outcome,
        'nextAction': action,
        'evidence': {'provider': status, 'chain': 'not_checked', 'wallet': wallet},
        'providerConfidentiality': 'not_established',
        'requireProviderPrivacy': None,
        'privacyPolicyPassed': None,
    }

def read_object(value):
    require(isinstance(value, dict), "Ожидается объект JSON.")
    return value


def run_preset(name, evidence):
    examples = ROOT / 'examples'
    if name == 'transparent-quote':
        return run_check({'stage':'preflight', 'source':'file', 'requirements':['shielded'],
                          'quote':load(examples, 'new-unfunded-quote')})
    if name == 'refund-replay':
        bundle = load(examples, 'tidepool-audit')
        return run_check({'stage':'refund','depositAddress':bundle['depositAddress'],
                          'requirements':['received','promise'], 'receipt':load(evidence / 'tidepool','wallet-receipt'),
                          'promise':promised.load_promise(examples / 'tidepool-promise.json')},
                         get=saved_request(bundle))
    if name == 'maya-sapling':
        return live.preflight_parameters(load(evidence / 'maya','order')['destination'], 'maya-regtest', ['shielded'])
    if name == 'multi-receiver-ua':
        registry = load_providers(PROVIDERS)
        rejects = registry['tidepool-testnet']['quoteAccepts']['unified']['level'] == 'unsupported'
        fixture = load(examples / 'fixtures','addresses')['addresses']
        address = fixture['ua-main-t-s-o' if rejects else 'ua-test-t-s-o']
        return live.preflight_parameters(address, 'maya-mainnet' if rejects else 'tidepool-testnet', ['shielded'], registry)
    raise ValueError('Неизвестный сценарий.')


def audit_address(address, promise):
    if promise is None:
        return address
    promised.validate_promise(promise)
    if not address:
        require(promise['binding'] == 'signed-quote',
                'Для audit нужно обещание, созданное по подписанной котировке.')
        require(promise['provider'] == 'tidepool-testnet', 'Обещание выдано для другого провайдера.')
        require(promise['signatureVerified'] is True, 'Для audit нужна проверенная подпись котировки.')
        address = promise['depositAddress']
        require(live.transparent(address), 'В обещании нет действительного депозитного адреса Tidepool Testnet.')
    if promise['binding'] == 'signed-quote':
        require(address == promise['depositAddress'], 'Обещание относится к другому заказу.')
    return address


def run_check(payload, get=live.fetch, quote_capture=None):
    require('preset' not in payload, 'Для примеров используйте /api/demo.')
    stage = payload.get('stage')
    rules = payload.get('requirements', [])
    require(isinstance(rules, list) and all(isinstance(x, str) and x in live.RULES for x in rules),
            'Неизвестная политика проверки.')
    if stage == 'preflight':
        source = payload.get('source')
        provider = payload.get('provider') or 'tidepool-testnet'
        if source == 'parameters':
            address = payload.get('refundTo')
            require(isinstance(address, str) and address.strip(), 'Укажите адрес возврата.')
            return live.preflight_parameters(address, provider, rules)
        require(provider == 'tidepool-testnet', 'Подписанные котировки поддерживаются только для tidepool-testnet.')
        status = None
        if source == 'address':
            status = live.status_for(payload.get('depositAddress'), get)
            quote = status['quoteResponse']
        elif source == 'file':
            quote = read_object(payload.get('quote'))
        else:
            raise ValueError('Выберите источник котировки.')
        report = live.preflight(quote, signed, rules, status=status)
        if payload.get('makePromise'):
            report['promise'] = promised.make_promise(report, quote, PROVIDERS)
        if quote_capture is not None:
            quote_capture.append(quote)
        return report
    if stage == 'refund':
        receipt = payload.get('receipt')
        if receipt is not None:
            read_object(receipt)
        promise = payload.get('promise')
        provider = payload.get('provider') or 'tidepool-testnet'
        if provider == maya_live.PROVIDER:
            require(promise is None and not payload.get('depositAddress'),
                    'Для MAYA укажите TXID депозита без адреса или файла обещания.')
            return maya_live.inspect_order(payload.get('inboundTxid'), rules, receipt, get)
        require(provider == 'tidepool-testnet' and not payload.get('inboundTxid'),
                'Для Tidepool укажите депозитный адрес или обещание. Для TXID выберите MAYA mainnet.')
        address = audit_address(payload.get('depositAddress'), promise)
        return live.inspect_order(address, signed, rules, receipt, get=get, promise=promise)
    raise ValueError('Неизвестный режим.')


def saved_request(bundle):
    def get(url):
        require(url in bundle['observations'], 'Нет сохранённого ответа для запрошенного источника.')
        return bundle['observations'][url]
    return get


def status_text(report, lang='ru'):
    provider = report.get('provider')
    label = load_providers(PROVIDERS)[provider]['label'][lang] if provider else 'Tidepool Testnet'
    lines = [f"{label} · {report['stage']} · {report['decision'].upper()}"]
    if 'refundPrivacy' in report:
        privacy = report['refundPrivacy']
        verdicts = {'yes':'ДА','no':'НЕТ','unknown':'НЕ УСТАНОВЛЕНО','risk':'РИСК'}
        if lang == 'en':
            verdicts = {'yes':'YES','no':'NO','unknown':'UNKNOWN','risk':'RISK'}
        lines.extend([f"Приватный возврат: {verdicts[privacy['canPromisePrivateRefund']]} ({privacy['code']})",
                      privacy['userMessage'][lang]])
    for check in report['checks'].values():
        test = check.get('testEn', check['test']) if lang == 'en' else check['test']
        message = check.get('messageEn', check['message']) if lang == 'en' else check['message']
        lines.append(f"{check['state'].upper():7} {test} — {message}")
    if 'outcomeMessage' in report:
        lines.append(report['outcomeMessage'][lang])
    if report.get('notice'):
        lines.append(report['notice'])
    return '\n'.join(lines)


class RequestReader(RawIOBase):
    """Apply one read deadline to the full request, including headers."""

    def __init__(self, connection):
        super().__init__()
        self.connection = connection
        self.deadline = monotonic() + 5

    def readable(self):
        return True

    def readinto(self, buffer):
        seconds = self.deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError('Request deadline exceeded')
        self.connection.settimeout(seconds)
        return self.connection.recv_into(buffer)


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, handler):
        self._slots = BoundedSemaphore(8)
        super().__init__(('127.0.0.1', port), handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def inline_hash(html, tag):
    content = html.split(b'<' + tag + b'>', 1)[1].split(b'</' + tag + b'>', 1)[0]
    digest = b64encode(hashlib.sha256(content).digest()).decode('ascii')
    return f"'sha256-{digest}'"


def build_server(evidence, port):
    html = (ROOT / 'index.html').read_bytes()
    wallet_file = ROOT / 'wallet-compatibility.html'
    wallet_html = wallet_file.read_bytes() if wallet_file.is_file() else None
    wallet_csp = None
    if wallet_html is not None:
        import re
        wallet_scripts = re.findall(rb'<script(?: [^>]*)?>(.*?)</script>', wallet_html, re.S)
        wallet_hashes = ' '.join(
            "'sha256-" + b64encode(hashlib.sha256(body).digest()).decode('ascii') + "'"
            for body in wallet_scripts
        )
        wallet_csp = (
            "default-src 'none'; connect-src 'none'; form-action 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; "
            f"style-src {inline_hash(wallet_html, b'style')}; script-src {wallet_hashes}"
        )
    else:
        html = html.replace('<a href="/wallet-compatibility.html">Wallets / Кошельки</a>'.encode(), b'')
    csp = (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
        f"style-src {inline_hash(html, b'style')}; script-src {inline_hash(html, b'script')}; connect-src 'self'"
    )
    evidence_root = evidence.resolve()
    cache_lock = Lock()
    cached_comparison = None
    cached_until = 0.0

    def comparison_content():
        nonlocal cached_comparison, cached_until
        with cache_lock:
            if monotonic() >= cached_until:
                cached_comparison = json.dumps(comparison(evidence), ensure_ascii=False).encode()
                cached_until = monotonic() + 30
            return cached_comparison

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.rfile.close()
            self.rfile = BufferedReader(RequestReader(self.connection))

        def local_request(self):
            host = self.headers.get('Host', '')
            return (host in (f'localhost:{self.server.server_port}', f'127.0.0.1:{self.server.server_port}')
                    and self.headers.get('Origin', 'http://' + host) == 'http://' + host
                    and self.headers.get('Sec-Fetch-Site') != 'cross-site')

        def end_headers(self):
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            active_csp = wallet_csp if (self.command == 'GET' and
                urlsplit(self.path).path == '/wallet-compatibility.html' and wallet_csp) else csp
            self.send_header('Content-Security-Policy', active_csp)
            super().end_headers()

        def send_content(self, code, mime, content):
            self.send_response(code)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def send_json(self, code, result):
            self.send_content(code, 'application/json', json.dumps(result, ensure_ascii=False).encode())

        def do_POST(self):
            if not self.local_request():
                return self.send_json(403, {'error': 'Проверку можно вызвать только локально.'})
            try:
                require(self.path in ('/api/check', '/api/demo', '/api/demo/maya', '/api/demo/refund-desk',
                                      DESK_IMPORT_PATH), 'Путь не найден.')
                require(self.headers.get_content_type() == 'application/json', 'Требуется JSON.')
                size = int(self.headers.get('Content-Length', 0))
                if self.path == DESK_IMPORT_PATH:
                    require(0 < size <= DESK_CASE_LIMIT, 'Case JSON must be between 1 and 2,048 bytes.')
                    raw = self.rfile.read(size)
                    require(len(raw) == size, 'Incomplete case JSON.')
                    return self.send_json(200, review_desk_case(raw))
                require(0 < size <= 400_000, 'Размер запроса превышает лимит или запрос пуст.')
                payload = read_object(json.loads(self.rfile.read(size)))
                if self.path == '/api/demo':
                    require(payload.keys() == {'preset'}, 'Укажите только имя примера.')
                    result = run_preset(payload['preset'], evidence)
                elif self.path == '/api/demo/maya':
                    result = replay_maya(evidence, payload)
                elif self.path == '/api/demo/refund-desk':
                    try:
                        result = refund_desk(evidence, payload)
                    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
                        return self.send_json(422, {'error': 'Recorded case unavailable or options invalid.'})
                else:
                    result = run_check(payload)
            except (ValueError, RuntimeError) as err:
                return self.send_json(422, {'error': str(err)})
            except (KeyError, TypeError, OSError, subprocess.SubprocessError):
                return self.send_json(422, {'error': 'Не удалось прочитать или проверить данные.'})
            self.send_json(200, result)

        def do_GET(self):
            if not self.local_request():
                return self.send_error(403)
            path = urlsplit(self.path).path
            if path == '/':
                return self.send_content(200, 'text/html', html)
            if path == '/wallet-compatibility.html' and wallet_html is not None:
                return self.send_content(200, 'text/html', wallet_html)
            if path in (DESK_SYNTHETIC_PATH, DESK_SYNTHETIC_DEMO_PATH):
                try:
                    raw = (ROOT / 'examples/refund-desk-synthetic.json').read_bytes()
                    if path == DESK_SYNTHETIC_DEMO_PATH:
                        return self.send_json(200, review_desk_case(raw, synthetic=True))
                    return self.send_content(200, 'application/json', raw)
                except (OSError, ValueError):
                    return self.send_json(422, {'error': 'Synthetic case unavailable.'})
            if path == '/api/comparison':
                try:
                    content = comparison_content()
                except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError):
                    return self.send_json(422, {'error': 'Не удалось проверить сохранённые доказательства.'})
                return self.send_content(200, 'application/json', content)
            if path.startswith('/evidence/'):
                rel = Path(path.removeprefix('/evidence/'))
                recorded_case = (len(rel.parts) == 2 and rel.parts[0] in {'maya', 'tidepool'}
                                 and rel.suffix == '.json')
                if recorded_case or rel == Path('maya-historical.json'):
                    try:
                        asset = (evidence_root / rel).resolve()
                        if asset.is_relative_to(evidence_root):
                            return self.send_content(200, 'application/json', asset.read_bytes())
                    except (OSError, RuntimeError):
                        pass
            self.send_error(404)

        def log_message(self, *args):
            pass

    return LocalServer(port, Handler)

def serve(evidence, port):
    with build_server(evidence, port) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


COMMAND_HELP = {
    'preflight': (
        'Проверить условия возврата до депозита.',
        '--refund-to --provider --quote --deposit-address --require --promise-out',
        (
            'refundcheck preflight --refund-to "$REFUND_ADDRESS" --require shielded',
            'refundcheck preflight --quote quote.json --promise-out promise.json --json',
        ),
        'Укажите свой адрес возврата в REFUND_ADDRESS или передайте подписанную котировку. '
        'Готовый офлайн-пример: refundcheck demo --preset transparent-quote (код 1).',
    ),
    'audit': (
        'Проверить возврат Tidepool или MAYAChain mainnet.',
        '--deposit-address --inbound-txid --provider --replay --wallet --require --save --promise',
        (
            'refundcheck audit --promise promise.json --wallet receipt.json --require received --require promise',
            'refundcheck audit --deposit-address "$DEPOSIT_ADDRESS" --json',
            'refundcheck audit --provider maya-mainnet --inbound-txid "$INBOUND_TXID" --json',
        ),
        'Депозитный адрес берётся из promise.json или из переменной DEPOSIT_ADDRESS. '
        'Для живой проверки нужен интернет. Готовый офлайн-пример: refundcheck demo --preset refund-replay.',
    ),
    'demo': (
        'Запустить сохранённые сценарии без сети и новых переводов.',
        '--preset --evidence',
        ('refundcheck demo', 'refundcheck demo --preset refund-replay --json'),
        'Без --preset выводятся все сценарии. Один пресет возвращает свой код проверки 0, 1 или 2.',
    ),
}


class RefundArgumentParser(argparse.ArgumentParser):
    """Filter help without changing which option orders the existing CLI accepts."""

    def format_help(self):
        command = sys.argv[1] if len(sys.argv) > 1 else None
        formatter = argparse.RawDescriptionHelpFormatter(self.prog)
        if command in ('verify', 'serve'):
            return super().format_help()
        if command not in COMMAND_HELP:
            formatter.add_usage('refundcheck {preflight,audit,demo,verify,serve} [параметры]', [], [])
            formatter.add_text(self.description)
            formatter.add_text('Справка по команде: refundcheck preflight --help, refundcheck audit --help, refundcheck demo --help.')
            formatter.add_text('Другие команды: refundcheck verify проверяет сохранённые возвраты, refundcheck serve запускает интерфейс.')
            formatter.add_text('Версия: refundcheck --version.')
            return formatter.format_help()

        description, options, examples, note = COMMAND_HELP[command]
        visible = set(options.split()) | {'--help', '--json', '--lang'}
        formatter.add_usage(f'refundcheck {command} [параметры]', [], [])
        formatter.add_text(description)
        formatter.start_section('параметры')
        formatter.add_arguments(action for action in self._actions if visible.intersection(action.option_strings))
        formatter.end_section()
        formatter.add_text('Примеры:\n' + '\n'.join('  ' + example for example in examples))
        formatter.add_text(note)
        return formatter.format_help()


def main():
    parser = RefundArgumentParser(prog="refundcheck", description=__doc__)
    parser.add_argument("--version", action="version", version=f"RefundCheck {TOOL_VERSION}")
    parser.add_argument("command", choices=("verify","serve","preflight","audit","demo"))
    parser.add_argument("--evidence", type=Path, default=ROOT/"evidence")
    parser.add_argument("--json", action="store_true", help="Отчёт в формате JSON")
    parser.add_argument("--port", type=int, default=4325)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--refund-to', help='Адрес возврата для проверки параметров')
    parser.add_argument('--provider', choices=tuple(load_providers(PROVIDERS)), default=None)
    source.add_argument('--quote', type=Path, help='Файл подписанной котировки (preflight)')
    source.add_argument('--deposit-address', help='Депозитный адрес заказа Tidepool Zcash testnet')
    source.add_argument('--inbound-txid', help='TXID исходного депозита Zcash для MAYAChain mainnet')
    source.add_argument('--replay', type=Path, help='Повторить сохранённую проверку заказа без сети')
    parser.add_argument('--wallet', type=Path, help='Локальная квитанция или JSON gettransaction')
    parser.add_argument('--require', dest='rules', action='append', choices=live.RULES, default=[], help='Обязательная проверка, можно указать несколько раз')
    parser.add_argument('--save', type=Path, help='Записать новый файл ответов провайдера и узла для audit --replay')
    parser.add_argument('--case', choices=('maya','tidepool'), help='Выбрать один записанный пример в verify')
    parser.add_argument('--promise-out', type=Path, help='Сохранить условия заказа для последующего аудита')
    parser.add_argument('--promise', type=Path, help='Обещание и адрес депозита из подписанной котировки')
    parser.add_argument('--lang', choices=('ru','en'), default='ru', help='Язык текстовых вердиктов')
    parser.add_argument("--preset", choices=PRESETS, help="Записанный сценарий для команды demo")
    args = parser.parse_args()
    try:
        require(args.command == 'demo' or args.preset is None, '--preset применяется к demo.')
        if args.command == 'demo':
            require(not any((args.quote, args.deposit_address, args.inbound_txid, args.replay,
                             args.refund_to, args.provider, args.wallet, args.rules, args.case,
                             args.save, args.promise, args.promise_out)),
                    'Для demo укажите --preset и при необходимости --json или --lang.')
            reports = {name: run_preset(name, args.evidence)
                       for name in ((args.preset,) if args.preset else PRESETS)}
            if args.json:
                print(json.dumps(reports[args.preset] if args.preset else reports, ensure_ascii=False, indent=2))
            else:
                print('\n\n'.join(f'{name}\n{status_text(report, args.lang)}' for name, report in reports.items()))
            return reports[args.preset]['exitCode'] if args.preset else 0
        if args.command != 'audit':
            require('promise' not in args.rules, '--require promise применяется к audit.')
        if args.command in ('verify', 'serve'):
            require(not any((args.quote, args.deposit_address, args.inbound_txid, args.replay, args.wallet, args.save, args.refund_to, args.provider, args.promise_out, args.promise)),
                    'Для проверки своего заказа выберите preflight или audit.')
        if args.command == 'serve':
            require(not (args.rules or args.case), 'Политика задаётся в форме на экране проверки.')
            serve(args.evidence, args.port)
            return 0
        if args.command == 'verify':
            if args.case:
                data = {'cases':[(shielded if args.case == 'maya' else transparent)(args.evidence / args.case)]}
            else:
                data = comparison(args.evidence)
            decisions = []
            for case in data['cases']:
                states = {'shielded': case['pool'] == 'sapling', 'received': case['recipientConfirmed'],
                          'provider-private': not (case['providerDisclosesRecipient'] or case['providerDisclosesAmount'])}
                case['policy'] = {r: ('pass' if states[r] else 'fail') for r in args.rules}
                case['decision'] = 'fail' if 'fail' in case['policy'].values() else 'pass'
                decisions.append(case['decision'])
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                for case in data['cases']:
                    print(f"{case['decision'].upper()}  {case['provider']}  {case['pool']}  {case['zats']} zat  block {case['height']}  {case['policy']}")
            return int('fail' in decisions)
        require(not args.case, '--case применяется к verify.')
        observations = {}
        def record_get(url):
            value = live.fetch(url)
            observations[url] = value
            return value
        receipt = read_object(json.loads(args.wallet.read_bytes())) if args.wallet else None
        if args.command == 'preflight':
            require(not args.promise, '--promise применяется к audit.')
            require(not args.inbound_txid, '--inbound-txid применяется к audit.')
            captured = []
            require(not(args.save or args.replay or args.wallet), '--save, --replay и --wallet применяются к audit.')
            src = 'parameters' if args.refund_to is not None else 'file' if args.quote else 'address' if args.deposit_address else None
            report = run_check({'stage':'preflight','requirements':args.rules,'source':src,'depositAddress':args.deposit_address,
                                'provider':args.provider,'refundTo':args.refund_to,
                                'quote':json.loads(args.quote.read_bytes()) if args.quote else None},
                               quote_capture=captured)
            if args.promise_out:
                record = promised.make_promise(report, captured[0] if captured else None, PROVIDERS)
                try:
                    promised.write_promise(record, args.promise_out)
                except FileExistsError:
                    raise ValueError(f'Файл обещания уже существует: {args.promise_out}') from None
        else:
            require(not(args.quote or args.refund_to is not None or args.promise_out), 'audit принимает --deposit-address или --replay.')
            provider = args.provider or (maya_live.PROVIDER if args.inbound_txid is not None else 'tidepool-testnet')
            require(provider in ('tidepool-testnet', maya_live.PROVIDER), 'Для выбранного провайдера нет живого аудита.')
            if provider == maya_live.PROVIDER:
                require(not (args.replay or args.save or args.deposit_address or args.promise),
                        'Для MAYA укажите --inbound-txid и при необходимости --wallet.')
            promise = promised.load_promise(args.promise) if args.promise else None
            address = args.deposit_address
            get = record_get
            if args.replay:
                require(not args.save, 'Для повтора укажите только --replay и при необходимости --wallet.')
                bundle = read_object(json.loads(args.replay.read_bytes()))
                require(bundle.get('schema') == 'refundcheck/tidepool-audit/v1','Неизвестный формат записи.')
                address, get = bundle['depositAddress'], saved_request(bundle)
            if provider == 'tidepool-testnet' and args.inbound_txid is None:
                address = audit_address(address, promise)
                require(address, 'Укажите --deposit-address, --replay или --promise.')
            report = run_check({'stage':'refund','provider':provider,'depositAddress':address,
                                'inboundTxid':args.inbound_txid,'requirements':args.rules,'receipt':receipt,
                                'promise':promise},
                               get=get)
            if args.save:
                # Only responses already available on the public testnet; wallet files stay separate.
                with args.save.open('x', encoding='utf8') as out:
                    json.dump({'schema':'refundcheck/tidepool-audit/v1','depositAddress':address,
                               'observations':observations}, out, ensure_ascii=False, indent=2)
        print(json.dumps(report,ensure_ascii=False,indent=2) if args.json else status_text(report, args.lang))
        return report['exitCode']
    except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as err:
        print("Проверка не пройдена:",err,file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
