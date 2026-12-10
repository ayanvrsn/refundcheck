"""Check Zcash refund terms before deposit, audit Tidepool refunds, or replay recorded evidence."""
import argparse
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

from probes import maya_gate, tidepool_gate, tidepool_live as live
from probes.refund_privacy import load_providers
from probes import promise as promised
from probes.promise import TOOL_VERSION

ROOT = Path(__file__).resolve().parent
PROVIDERS = ROOT / "providers.json"
PRESETS = ("transparent-quote", "multi-receiver-ua", "maya-sapling", "refund-replay")


def load(directory, name):
    return json.loads((directory / (name + ".json")).read_bytes())


def require(value, message):
    if not value:
        raise ValueError(message)


def signed(quote):
    for node in (os.getenv("REFUND_NODE"), shutil.which("node"), "/Applications/ChatGPT.app/Contents/Resources/node"):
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


def shielded(directory):
    order, status, wallet, tx, event = [load(directory, n) for n in
        ("order", "maya-status", "wallet-and-observer", "observer-refund", "maya-refund-event")]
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
    require(len(tx["outputs"]) == wallet["transparent_outputs"], "Неполные открытые выходы")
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


def read_object(value):
    require(isinstance(value, dict), "Ожидается объект JSON.")
    return value


def run_preset(name, evidence):
    examples = ROOT / 'examples'
    if name == 'transparent-quote':
        return run_check({'stage':'preflight', 'source':'file', 'requirements':['shielded'],
                          'quote':load(examples, 'new-unfunded-quote')}, evidence)
    if name == 'refund-replay':
        bundle = load(examples, 'tidepool-audit')
        return run_check({'stage':'refund','depositAddress':bundle['depositAddress'],
                          'requirements':['received','promise'], 'receipt':load(evidence / 'tidepool','wallet-receipt'),
                          'promise':promised.load_promise(examples / 'tidepool-promise.json')},
                         evidence, get=saved_request(bundle))
    if name == 'maya-sapling':
        return live.preflight_parameters(load(evidence / 'maya','order')['destination'], 'maya-regtest', ['shielded'])
    if name == 'multi-receiver-ua':
        registry = load_providers(PROVIDERS)
        rejects = registry['tidepool-testnet']['quoteAccepts']['unified']['level'] == 'unsupported'
        fixture = load(examples / 'fixtures','addresses')['addresses']
        address = fixture['ua-main-t-s-o' if rejects else 'ua-test-t-s-o']
        return live.preflight_parameters(address, 'maya-mainnet' if rejects else 'tidepool-testnet', ['shielded'], registry)
    raise ValueError('Неизвестный сценарий.')


def run_check(payload, evidence, get=live.fetch, dry=live.dry_example, quote_capture=None):
    if 'preset' in payload:
        return run_preset(payload['preset'], evidence)
    stage = payload.get('stage')
    rules = payload.get('requirements', [])
    require(isinstance(rules, list) and all(isinstance(x, str) and x in live.RULES for x in rules),
            'Неизвестная политика проверки.')
    if stage == 'preflight':
        source = payload.get('source')
        provider = payload.get('provider') or 'tidepool-testnet'
        if source == 'parameters':
            address = payload.get('refundTo')
            require(isinstance(address, str), 'Укажите адрес возврата.')
            return live.preflight_parameters(address, provider, rules)
        require(provider == 'tidepool-testnet', 'Подписанные котировки поддерживаются только для tidepool-testnet.')
        status = None
        if source == 'example':
            require(not payload.get('makePromise'), 'Обещание по пробной котировке не создаётся: у неё нет заказа.')
            quote = dry(load(evidence / 'tidepool', 'quote'))
        elif source == 'address':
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
        if promise is not None:
            promised.validate_promise(promise)
        return live.inspect_order(payload.get('depositAddress'), signed, rules, receipt, get=get, promise=promise)
    raise ValueError('Неизвестный режим.')


def saved_request(bundle):
    def get(url):
        require(url in bundle['observations'], 'Нет сохранённого ответа для запрошенного источника.')
        return bundle['observations'][url]
    return get


def status_text(report, lang='ru'):
    provider = report.get('provider')
    label = load_providers(PROVIDERS)[provider]['label']['ru'] if provider else 'Tidepool Testnet'
    lines = [f"{label} · {report['stage']} · {report['decision'].upper()}"]
    if 'refundPrivacy' in report:
        privacy = report['refundPrivacy']
        verdicts = {'yes':'ДА','no':'НЕТ','unknown':'НЕ УСТАНОВЛЕНО','risk':'РИСК'}
        if lang == 'en':
            verdicts = {'yes':'YES','no':'NO','unknown':'UNKNOWN','risk':'RISK'}
        lines.extend([f"Приватный возврат: {verdicts[privacy['canPromisePrivateRefund']]} ({privacy['code']})",
                      privacy['userMessage'][lang]])
    for check in report['checks'].values():
        lines.append(f"{check['state'].upper():7} {check['test']} — {check['message']}")
    if 'outcomeMessage' in report:
        lines.append(report['outcomeMessage'][lang])
    if report.get('notice'):
        lines.append(report['notice'])
    return '\n'.join(lines)


def build_server(evidence, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                require(self.path == '/api/check', 'Путь не найден.')
                host = self.headers.get('Host', '')
                require(host in (f'localhost:{self.server.server_port}', f'127.0.0.1:{self.server.server_port}')
                        and self.headers.get('Origin', 'http://' + host) == 'http://' + host
                        and self.headers.get('Sec-Fetch-Site') != 'cross-site', 'Проверку можно вызвать только локально.')
                require(self.headers.get_content_type() == 'application/json', 'Требуется JSON.')
                size = int(self.headers.get('Content-Length', 0))
                require(0 < size <= 200_000, 'Размер запроса превышает лимит или запрос пуст.')
                payload = read_object(json.loads(self.rfile.read(size)))
                result = run_check(payload, evidence)
                code = 200
            except (KeyError, ValueError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as err:
                result, code = {'error':str(err)}, 422
            content = json.dumps(result, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            path = urlsplit(self.path).path
            try:
                if path == "/api/comparison":
                    content = json.dumps(comparison(evidence), ensure_ascii=False).encode()
                    mime = "application/json"
                elif path == "/":
                    content = (ROOT / "index.html").read_bytes()
                    mime = "text/html"
                elif path.startswith("/evidence/"):
                    rel = Path(path.removeprefix("/evidence/"))
                    if len(rel.parts) != 2 or rel.parts[0] not in {"maya", "tidepool"} or rel.suffix != ".json":
                        return self.send_error(404)
                    asset = (evidence / rel).resolve()
                    if not asset.is_relative_to(evidence.resolve()):
                        return self.send_error(404)
                    content = asset.read_bytes()
                    mime = "application/json"
                else:
                    return self.send_error(404)
                code = 200
            except FileNotFoundError as err:
                if path != "/api/comparison":
                    return self.send_error(404)
                code, mime, content = 422, "application/json", json.dumps({"error": "Нет снимка " + Path(err.filename).name}).encode()
            except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as err:
                code, mime, content = 422, "application/json", json.dumps({"error": str(err)}).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
        def log_message(self,*args):
            pass
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(evidence, port):
    with build_server(evidence, port) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


COMMAND_HELP = {
    'preflight': (
        'Проверить условия возврата до депозита.',
        '--refund-to --provider --quote --deposit-address --dry-example --require --promise-out',
        (
            'refundcheck preflight --refund-to "$REFUND_ADDRESS" --require shielded',
            'refundcheck preflight --quote quote.json --promise-out promise.json --json',
        ),
        'Укажите свой адрес возврата в REFUND_ADDRESS или передайте подписанную котировку. '
        'Готовый офлайн-пример: refundcheck demo --preset transparent-quote (код 1).',
    ),
    'audit': (
        'Проверить фактический возврат Tidepool и сверить обещание.',
        '--deposit-address --replay --wallet --require --save --promise',
        (
            'refundcheck audit --promise promise.json --wallet receipt.json --require received --require promise',
            'refundcheck audit --deposit-address "$DEPOSIT_ADDRESS" --json',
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
    source.add_argument('--dry-example', action='store_true', help='Свежая пробная подписанная котировка без депозита')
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
            require(not any((args.quote, args.deposit_address, args.dry_example, args.replay,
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
            require(not any((args.quote, args.deposit_address, args.dry_example, args.replay, args.wallet, args.save, args.refund_to, args.provider, args.promise_out, args.promise)),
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
            require(not (args.dry_example and args.promise_out),
                    'Обещание по пробной котировке не создаётся: у неё нет заказа.')
            captured = []
            require(not(args.save or args.replay or args.wallet), '--save, --replay и --wallet применяются к audit.')
            src = 'parameters' if args.refund_to is not None else 'file' if args.quote else 'address' if args.deposit_address else 'example' if args.dry_example else None
            report = run_check({'stage':'preflight','requirements':args.rules,'source':src,'depositAddress':args.deposit_address,
                                'provider':args.provider,'refundTo':args.refund_to,
                                'quote':json.loads(args.quote.read_bytes()) if args.quote else None},
                               args.evidence, quote_capture=captured)
            if args.promise_out:
                record = promised.make_promise(report, captured[0] if captured else None, PROVIDERS)
                try:
                    promised.write_promise(record, args.promise_out)
                except FileExistsError:
                    raise ValueError(f'Файл обещания уже существует: {args.promise_out}') from None
        else:
            require(not(args.quote or args.dry_example or args.refund_to is not None or args.provider or args.promise_out), 'audit принимает --deposit-address или --replay.')
            promise = promised.load_promise(args.promise) if args.promise else None
            address = args.deposit_address
            get = record_get
            if args.replay:
                require(not args.save, 'Для повтора укажите только --replay и при необходимости --wallet.')
                bundle = read_object(json.loads(args.replay.read_bytes()))
                require(bundle.get('schema') == 'refundcheck/tidepool-audit/v1','Неизвестный формат записи.')
                address, get = bundle['depositAddress'], saved_request(bundle)
            if address is None and promise is not None:
                require(promise['binding'] == 'signed-quote',
                        'Для audit нужно обещание, созданное по подписанной котировке.')
                require(promise['provider'] == 'tidepool-testnet', 'Обещание выдано для другого провайдера.')
                address = promise['depositAddress']
                require(live.transparent(address), 'В обещании нет действительного депозитного адреса Tidepool Testnet.')
            require(address, 'Укажите --deposit-address, --replay или --promise.')
            if promise is not None and promise['binding'] == 'signed-quote':
                require(address == promise['depositAddress'], 'Обещание относится к другому заказу.')
            report = run_check({'stage':'refund','depositAddress':address,'requirements':args.rules,'receipt':receipt,
                                'promise':promise},
                               args.evidence, get=get)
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
