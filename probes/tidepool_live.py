"""Read-only order inspection and signed quote verification for Tidepool's native Zcash testnet route."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from . import refund_privacy, zcash_addr
from .promise import check_promise, missing_promise
from .tidepool_gate import HASH, TAZ, refund_hash, confirmed_output, require

BASE = 'https://www.usetidepool.tech'
SCAN = 'https://api.testnet.cipherscan.app/api/tx/'
PROVIDERS_PATH = Path(__file__).resolve().parents[1] / 'providers.json'
RULES = ('shielded', 'provider-private', 'received', 'promise')
_SHIELDED_STATES = {'yes': 'pass', 'no': 'fail', 'risk': 'fail', 'unknown': 'unknown'}
SHIELDED_POOLS = {
    'sapling': ('sapling', 'saplingOutputCount', 'valueBalanceSaplingZat'),
    'orchard': ('orchard', 'orchardActions', 'valueBalanceOrchardZat'),
    'ironwood': ('orchard', 'ironwoodActions', 'valueBalanceIronwoodZat'),
}


def transparent(address):
    info = zcash_addr.classify(address)
    return info['valid'] and info['kind'] == 'transparent' and info['network'] == 'test'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    if os.getenv('REFUNDCHECK_OFFLINE') == '1':
        raise ValueError('Сетевые запросы отключены (REFUNDCHECK_OFFLINE=1).')
    req = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'RefundCheck/1.0'})
    try:
        with build_opener(NoRedirect()).open(req, timeout=12) as response:
            blob = response.read(2_000_001)
        require(len(blob) <= 2_000_000, 'Слишком большой ответ узла.')
        result = json.loads(blob)
        require(isinstance(result, dict), 'Неизвестный формат ответа узла.')
        return result
    except HTTPError as exc:
        raise ValueError(f'Внешний сервис вернул HTTP {exc.code}. Проверьте адрес заказа и доступность сервиса.') from None
    except (URLError, TimeoutError) as exc:
        raise ValueError('Внешний сервис недоступен. Повторите проверку позже.') from exc


def status_for(address, get=fetch):
    require(transparent(address), 'Введите прозрачный депозитный адрес заказа Zcash testnet (tm… или t2…).')
    response = get(BASE + '/v0/status?' + urlencode({'depositAddress': address}))
    quote = response['quoteResponse']
    require(quote['quote'].get('depositAddress') == address and quote['quoteRequest'].get('dry') is False,
            'Ответ провайдера не соответствует запрошенному депозиту.')
    require(quote.get('correlationId') and quote['correlationId'] == response.get('correlationId'),
            'Идентификаторы статуса и заказа расходятся.')
    return response


def row(test, state, message):
    return {'test': test, 'state': state, 'message': message}


def _refund_privacy(refund_to, provider, providers):
    if providers is None:
        providers = refund_privacy.load_providers(PROVIDERS_PATH)
    return refund_privacy.verdict(refund_to, provider, providers)


def _shielded_check(privacy):
    return row('Защищённое получение', _SHIELDED_STATES[privacy['canPromisePrivateRefund']],
               privacy['userMessage']['ru'])


def _pending_receipt():
    return row('Получение подтверждено кошельком', 'unknown',
               'Для этого нужна состоявшаяся возвратная транзакция и запись кошелька.')


def preflight(quote, verify, requirements=(), now=None, status=None, provider='tidepool-testnet', providers=None):
    requirements = tuple(requirements)
    require(provider == 'tidepool-testnet', 'Подписанные котировки поддерживаются только для tidepool-testnet.')
    require('promise' not in requirements, '--require promise применяется к audit.')
    verify(quote)
    req, terms = quote['quoteRequest'], quote['quote']
    require(req['originAsset'] == TAZ and req['refundType'] == 'ORIGIN_CHAIN' and req['depositType'] == 'ORIGIN_CHAIN',
            'Поддерживается возврат нативного TAZ на исходную сеть Tidepool.')
    require(isinstance(req.get('dry'), bool) and isinstance(req.get('refundTo'), str) and req['refundTo'],
            'У котировки нет типа или адреса возврата.')
    if not req['dry']:
        require(transparent(terms.get('depositAddress')), 'Некорректный депозитный адрес котировки.')
    deadline = req['deadline'] if req['dry'] else terms.get('deadline', req.get('deadline'))
    require(isinstance(deadline, str) and deadline, 'В подписанной котировке нет срока действия.')
    expiry = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
    require(expiry.tzinfo is not None, 'В котировке не указан часовой пояс.')
    expired = expiry <= (now or datetime.now(timezone.utc))
    already_started = status is not None and status.get('status') != 'PENDING_DEPOSIT'

    privacy = _refund_privacy(req['refundTo'], provider, providers)
    results = {
        'shielded': _shielded_check(privacy),
        'provider-private': row('Условия скрыты в публичном ответе провайдера',
                                'fail' if status is not None else 'unknown',
                                'Публичный запрос статуса по депозитному адресу раскрывает refundTo и параметры котировки.'
                                if status is not None else 'Котировка содержит адрес, но доступность публичного статуса не проверена.'),
        'received': _pending_receipt()
    }
    report = {'stage':'preflight', 'source':'quote', 'provider':provider, 'refundPrivacy':privacy,
              'order':quote.get('correlationId'), 'dry':req['dry'], 'expired':expired,
              'deadline':expiry.isoformat(), 'alreadyStarted':already_started, 'providerStatus':status.get('status') if status else None,
              'quoteAmountZats':int(terms['amountIn']), 'refundTo':req['refundTo'],
              'depositAddress':None if req['dry'] else terms['depositAddress'], 'checks':results, 'signatureVerified':True}
    if expired:
        report['notice'] = 'Срок котировки истёк. Доступна только проверка ранее объявленных условий.'
    elif already_started:
        report['notice'] = 'Заказ уже обрабатывался. Здесь показаны условия исходной котировки.'
    elif req['dry']:
        report['notice'] = 'Пробная котировка Tidepool без создания заказа или депозита.'
    return evaluate(report, requirements)


def preflight_parameters(refund_to, provider, requirements=(), providers=None):
    requirements = tuple(requirements)
    require('promise' not in requirements, '--require promise применяется к audit.')
    privacy = _refund_privacy(refund_to, provider, providers)
    report = {
        'stage': 'preflight', 'source': 'parameters', 'provider': provider,
        'order': None, 'dry': None, 'expired': False, 'alreadyStarted': False,
        'deadline': None, 'providerStatus': None, 'quoteAmountZats': None,
        'refundTo': refund_to, 'depositAddress': None, 'signatureVerified': False,
        'notice': 'Проверены только параметры заказа. Подпись провайдера не проверялась.',
        'checks': {
            'shielded': _shielded_check(privacy),
            'provider-private': row(
                'Условия скрыты в публичном ответе провайдера', 'unknown',
                'Публичность условий у провайдера не проверялась: проверены только параметры заказа.',
            ),
            'received': _pending_receipt(),
        },
        'refundPrivacy': privacy,
    }
    return evaluate(report, requirements)


def evaluate(report, requirements):
    requirements = list(dict.fromkeys(requirements))
    require(all(r in RULES for r in requirements), 'Неизвестное требование политики.')
    checks = [report['checks'][r]['state'] for r in requirements]
    invalid = any(c == 'fail' for c in checks)
    incomplete = any(c == 'unknown' for c in checks) or (report['stage'] == 'preflight' and (report['expired'] or report['alreadyStarted']))
    report.update(requirements=requirements, decision='fail' if invalid else 'unknown' if incomplete else
                  'pass' if requirements else 'observed', exitCode=1 if invalid else 2 if incomplete else 0)
    return report


def wallet_check(receipt, address, txid, vout, expected, observer, order, deposits, network="test"):
    if receipt is None:
        return row('Получение подтверждено кошельком', 'unknown', 'Добавьте локальную квитанцию или экспорт gettransaction.')
    try:
        if 'schema' in receipt:
            valid = (receipt['schema'] == 'zcash-wallet-observation/v1' and receipt['network'] == network
                     and receipt['quoteCorrelationId'] == order and receipt['depositTxid'] in deposits
                     and receipt['pool'] == 'transparent' and receipt['category'] == 'receive'
                     and receipt['observedTxid'] == txid and receipt['address'] == address
                     and type(receipt['amountZat']) is int and receipt['amountZat'] == expected
                     and receipt['vout'] == vout and receipt.get('spendable') is True)
        else:
            def correct(detail):
                return (detail.get('category') == 'receive' and detail.get('address') == address
                        and detail.get('vout') == vout and Decimal(str(detail['amount'])) * 10**8 == expected
                        and not detail.get('involvesWatchonly') and detail.get('spendable') is not False)
            valid = (not receipt.get('involvesWatchonly') and receipt.get('spendable') is not False
                     and receipt['txid'].lower() == txid and sum(correct(d) for d in receipt['details']) == 1)
        valid = (valid and int(receipt['confirmations']) >= 1 and receipt['blockhash'] == observer['blockHash'])
        if receipt.get('blockheight') is not None:
            valid = valid and int(receipt['blockheight']) == int(observer['blockHeight'])
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
        valid = False
    return row('Получение подтверждено кошельком', 'pass' if valid else 'fail',
               'Получающий кошелёк зафиксировал точный выход, сумму и блок.' if valid else
               'Локальная запись не подтверждает txid, выход, сумму и блок этого возврата.')


def _observer_count(transaction, field):
    try:
        return int(transaction.get(field) or 0)
    except (ValueError, TypeError, OverflowError):
        return 0


def public_refund_addresses(address, network):
    targets = [address]
    info = zcash_addr.classify(address)
    if not info['valid'] or info['network'] != network or not info['hasTransparent']:
        return targets
    if info['kind'] == 'tex':
        _, hash160, _ = zcash_addr._bech32_decode(address)
        targets.append(zcash_addr.encode_transparent('p2pkh', hash160, network))
    elif info['kind'] == 'unified':
        hrp, payload, _ = zcash_addr._bech32_decode(address)
        items = zcash_addr._decode_unified(hrp, payload)
        for code, kind in ((0, 'p2pkh'), (1, 'p2sh')):
            if code in items:
                targets.append(zcash_addr.encode_transparent(kind, items[code], network))
    return targets


def shielded_inflows(chain, address, amount):
    """Public net movements compatible with the address, never a note receipt."""
    receivers = zcash_addr.classify(address)['shieldedTypes']
    inflows = {}
    for pool, (receiver, count, balance) in SHIELDED_POOLS.items():
        net = -_observer_count(chain, balance)
        if receiver in receivers and _observer_count(chain, count) > 0 and net >= amount:
            inflows[pool] = net
    return inflows


def _inspect_nontransparent_refund(report, chain, txid, address, amount, latest_deposit):
    checks = report['checks']
    confirmations = _observer_count(chain, 'confirmations')
    confirmed = (chain.get('txid') == txid and chain.get('isCanonical') is True
                 and chain.get('status') == 'confirmed' and confirmations >= 1)
    message = 'Подтверждение возвратной транзакции в сети Zcash не установлено.'
    if confirmed:
        require(HASH.fullmatch(chain.get('blockHash') or '') and int(chain['blockHeight']) >= latest_deposit,
                'Блок возврата не подтверждён или предшествует депозиту.')
        report.update(refundTxid=txid, confirmations=confirmations, chainSource=SCAN + txid)
        message = 'В подтверждённой транзакции защищённый возврат не установлен.'
        outputs = chain.get('outputs')
        targets = public_refund_addresses(address, 'test')
        transparent_absent = isinstance(outputs, list) and all(
            isinstance(output, dict) and output.get('address') not in targets for output in outputs
        )
        inflows = shielded_inflows(chain, address, amount)
        if transparent_absent and inflows:
            report['shieldedPoolInflowsZats'] = inflows
            report['actualPool'] = 'shielded-candidate'
            message = 'В защищённый пул поступила сумма не меньше возврата. Получатель пока не подтверждён.'
            if checks['promise']['code'] == 'PROMISE_PENDING':
                checks['promise'] = {
                    **row(checks['promise']['test'], 'unknown', message),
                    'code': 'PROMISE_SHIELDED_UNVERIFIED',
                }

    checks['shielded'] = row(checks['shielded']['test'], 'unknown', message)
    checks['received'] = row(checks['received']['test'], 'unknown', message)


def inspect_order(address, verify, requirements, receipt=None, get=fetch, promise=None):
    status = status_for(address, get)
    quote = status['quoteResponse']
    report = preflight(quote, verify, status=status)
    report.update(stage='refund', notice='', confirmedRefund=False)
    checks = report['checks']
    checks['promise'] = (missing_promise() if promise is None else
                         check_promise(promise, status, address, report, PROVIDERS_PATH))
    state = status['status']
    # A SUCCESS with refundedAmount is often change/excess, not a cancelled order.
    if state not in ('REFUNDED', 'FAILED') or not status.get('swapDetails', {}).get('refundedAmount'):
        for key in ('received','shielded'):
            report['checks'][key] = row(report['checks'][key]['test'], 'unknown',
                f'Статус {state}. Подтверждённый возврат неисполненного заказа пока не установлен.')
        return evaluate(report, requirements)
    details = status['swapDetails']
    amount = int(details['refundedAmount'])
    require(amount > 0 and amount <= int(details['depositedAmount']), 'Некорректная сумма возврата.')
    require(amount == int(details['depositedAmount']),
            'Нельзя подтвердить полный возврат: возвращённая сумма меньше депозита.')
    txid = refund_hash(status)
    listed = lambda field: {leg['hash'].lower() for leg in details.get(field, [])}
    deposits = listed('originChainTxHashes')
    require(0 < len(deposits) <= 16 and all(HASH.fullmatch(h) for h in deposits),
            'Невозможно однозначно проверить список исходных депозитов.')
    require(txid in listed('destinationChainTxHashes') and txid not in deposits,
            'Исходящий возврат не подтверждён провайдером или совпал с депозитом.')
    for leg in status.get('tidepool', {}).get('explorer', []):
        if 'sweep' in leg.get('label','').lower():
            require(urlsplit(leg['url']).path.rstrip('/').split('/')[-1].lower() != txid,
                    'Вместо возврата указан перевод в казначейство.')
    credited = 0
    latest_deposit = 0
    for h in deposits:
        tx = get(SCAN + h)
        require(tx['txid'] == h and tx['isCanonical'] is True and tx['status'] == 'confirmed'
                and int(tx['confirmations']) >= 1, 'Депозит ещё не подтверждён узлом Zcash.')
        parts = [int(o['value']) for o in tx['outputs'] if o.get('address') == address]
        require(parts, 'Транзакция депозита не платит на адрес заказа.')
        height = int(tx['blockHeight'])
        require(height > 0 and HASH.fullmatch(tx.get('blockHash') or ''), 'В ответе узла нет блока депозита.')
        latest_deposit = max(latest_deposit, height)
        credited += sum(parts)
    require(credited == int(details['depositedAmount']), 'Внесённая сумма не совпала с данными сети.')
    chain = get(SCAN + txid)
    to = quote['quoteRequest']['refundTo']
    if not transparent(to):
        _inspect_nontransparent_refund(report, chain, txid, to, amount, latest_deposit)
        return evaluate(report, requirements)
    vout = confirmed_output(chain, txid, to, amount)
    require(int(chain['blockHeight']) >= latest_deposit, 'Блок возврата предшествует депозиту.')
    report['checks']['shielded'] = row('Защищённое получение','fail','Возврат найден в открытом выходе Zcash. Адрес и сумма публичны.')
    report['checks']['received'] = wallet_check(receipt, to, txid, vout, amount, chain, report['order'], deposits)
    report.update(confirmedRefund=True, reason=details.get('refundReason'), refundTxid=txid,
                  depositTxids=sorted(deposits), refundZats=amount, vout=vout, height=int(chain['blockHeight']),
                  blockHash=chain['blockHash'], confirmations=int(chain['confirmations']), chainSource=SCAN + txid)
    if checks['promise']['code'] == 'PROMISE_PENDING':
        checks['promise'] = check_promise(promise, status, address, report, PROVIDERS_PATH)
    report['outcomeMessage'] = refund_privacy.outcome_message(amount, 'test', checks['received']['state'])
    return evaluate(report, requirements)
