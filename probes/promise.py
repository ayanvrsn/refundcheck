"""Record a preflight privacy verdict and compare it with an observed refund."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json

from .refund_privacy import providers_sha256

TOOL_VERSION = '1.1.4'
SCHEMA = 'refundcheck/promise/v1'
PROMISE_KEYS = {
    'schema', 'toolVersion', 'createdAt', 'binding', 'provider', 'orderId',
    'depositAddress', 'refundTo', 'quoteSha256', 'signatureVerified',
    'quoteExpiredAtCreation', 'providerStatusAtCreation', 'providersSha256', 'refundPrivacy',
}
MESSAGES = {
    'PROMISE_PENDING': 'Возврат ещё не состоялся. Обещание пока не проверено.',
    'PROMISE_BROKEN': 'Обещан приватный возврат, но средства пришли на прозрачный выход. Обещание нарушено.',
    'PROMISE_WARNING_CONFIRMED': (
        'Записанный вердикт предупреждал о прозрачном возврате. Возврат действительно пришёл на прозрачный выход.'
    ),
    'PROMISE_RESOLVED_TRANSPARENT': 'В записанном вердикте результат был неизвестен. Возврат пришёл на прозрачный выход.',
    'PROMISE_RISK_RESOLVED': 'В записанном вердикте был отмечен риск. Возврат пришёл на прозрачный выход.',
    'PROMISE_QUOTE_MISMATCH': 'Котировка заказа у провайдера отличается от той, по которой выдано обещание.',
    'PROMISE_VERDICT_MISMATCH': 'Вердикт в файле не совпадает с повторной проверкой подписанной котировки.',
    'PROMISE_REGISTRY_CHANGED': 'Исходный реестр недоступен: исторический вердикт нельзя подтвердить.',
    'PROMISE_MISSING': 'Обещание до депозита не передано.',
}
VERDICTS = {
    'yes': ('fail', 'PROMISE_BROKEN'),
    'no': ('pass', 'PROMISE_WARNING_CONFIRMED'),
    'unknown': ('pass', 'PROMISE_RESOLVED_TRANSPARENT'),
    'risk': ('pass', 'PROMISE_RISK_RESOLVED'),
}
REGISTRY_NOTICE = 'Реестр провайдеров изменился после выдачи обещания.'


def _quote_sha256(quote):
    canonical = json.dumps(quote, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return sha256(canonical.encode('utf-8')).hexdigest()


def make_promise(report, quote, providers_path):
    signed = quote is not None
    if signed and quote['quoteRequest']['dry']:
        raise ValueError('Обещание по пробной котировке не создаётся: у неё нет заказа.')
    return {
        'schema': SCHEMA,
        'toolVersion': TOOL_VERSION,
        'createdAt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'binding': 'signed-quote' if signed else 'parameters-only',
        'provider': report['provider'],
        'orderId': quote['correlationId'] if signed else None,
        'depositAddress': quote['quote']['depositAddress'] if signed else None,
        'refundTo': report['refundTo'],
        'quoteSha256': _quote_sha256(quote) if signed else None,
        'signatureVerified': report['signatureVerified'] if signed else False,
        'quoteExpiredAtCreation': report['expired'] if signed else None,
        'providerStatusAtCreation': report['providerStatus'] if signed else None,
        'providersSha256': providers_sha256(providers_path),
        'refundPrivacy': deepcopy(report['refundPrivacy']),
    }


def write_promise(promise, path):
    serialized = json.dumps(promise, ensure_ascii=False, indent=2) + '\n'
    with open(path, 'x', encoding='utf-8') as output:
        output.write(serialized)


def load_promise(path):
    with open(path, encoding='utf-8') as source:
        promise = json.load(source)
    return validate_promise(promise)


def validate_promise(promise):
    if not isinstance(promise, dict) or promise.get('schema') != SCHEMA or not PROMISE_KEYS <= promise.keys():
        raise ValueError('Неизвестный или неполный формат обещания.')
    return promise


def _row(state, code):
    return {
        'test': 'Вердикт совпал с фактическим возвратом',
        'state': state,
        'message': MESSAGES[code],
        'code': code,
    }


def missing_promise():
    return _row('unknown', 'PROMISE_MISSING')


def check_promise(promise, status, address, report, providers_path):
    if promise['binding'] != 'signed-quote':
        raise ValueError('Для audit нужно обещание, созданное по подписанной котировке.')
    if promise['provider'] != 'tidepool-testnet':
        raise ValueError('Обещание выдано для другого провайдера.')
    if promise['signatureVerified'] is not True or report['signatureVerified'] is not True:
        raise ValueError('Для audit нужна проверенная подпись котировки.')
    quote = status['quoteResponse']
    if promise['depositAddress'] != address or quote['quote'].get('depositAddress') != address:
        raise ValueError('Обещание относится к другому заказу.')
    # The correlation ID is provider metadata. The signed deposit and refund
    # addresses, verified quote and its digest establish the binding.
    if promise['orderId'] != status['correlationId']:
        raise ValueError('Обещание относится к другому заказу.')

    if promise['quoteSha256'] != _quote_sha256(quote) or promise['refundTo'] != quote['quoteRequest']['refundTo']:
        return _row('fail', 'PROMISE_QUOTE_MISMATCH')

    privacy = promise['refundPrivacy']
    if not isinstance(privacy, dict) or privacy.get('refundTo') != promise['refundTo']:
        return _row('fail', 'PROMISE_VERDICT_MISMATCH')

    if promise['providersSha256'] != providers_sha256(providers_path):
        notice = report.get('notice') or ''
        if REGISTRY_NOTICE not in notice:
            report['notice'] = f'{notice} {REGISTRY_NOTICE}'.strip()
        return _row('unknown', 'PROMISE_REGISTRY_CHANGED')

    verified = report['refundPrivacy']
    for field in ('canPromisePrivateRefund', 'code', 'refundTo'):
        if privacy.get(field) != verified[field]:
            return _row('fail', 'PROMISE_VERDICT_MISMATCH')
    if not report['confirmedRefund']:
        return _row('unknown', 'PROMISE_PENDING')
    return _row(*VERDICTS[verified['canPromisePrivateRefund']])
