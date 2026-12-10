"""Read-only MAYAChain mainnet audit backed by Midgard and a Zcash observer."""
from . import refund_privacy, tidepool_live, zcash_addr
from .tidepool_gate import HASH, confirmed_output, require

MIDGARD = 'https://midgard.mayachain.info/v2/actions?txid='
SCAN = 'https://api.mainnet.cipherscan.app/api/tx/'
NATIVE_ZEC = 'ZEC.ZEC'
PROVIDER = 'maya-mainnet'


def _native_amount(leg):
    coins = [coin for coin in leg['coins'] if coin['asset'] == NATIVE_ZEC]
    require(len(coins) == 1, 'MAYA must identify a single native ZEC amount.')
    amount = int(coins[0]['amount'])
    require(amount > 0, 'MAYA reported an invalid ZEC amount.')
    return amount


def _block_height(tx, txid):
    require(tx['txid'] == txid and tx['isCanonical'] is True and tx['status'] == 'confirmed'
            and int(tx['confirmations']) > 0 and HASH.fullmatch(tx['blockHash'])
            and int(tx['blockHeight']) > 0, 'The Zcash observer did not confirm the expected transaction.')
    return int(tx['blockHeight'])


def _check(test_ru, test_en, state, message_ru, message_en):
    return {**tidepool_live.row(test_ru, state, message_ru), 'testEn': test_en, 'messageEn': message_en}


def _shielded_receipt_pool(receipt, address, tx, txid, amount, receivers):
    """Corroborate an address-scoped local wallet export against public tx fields."""
    if (receipt.get('schema') != 'refundcheck/shielded-wallet/v1' or receipt.get('address') != address
            or receipt.get('blockHash') != tx['blockHash'] or not isinstance(receipt.get('notes'), list)):
        return None
    matches = {}
    for note in receipt['notes']:
        if not isinstance(note, dict) or note.get('txid') != txid:
            continue
        pool = note.get('pool')
        if not isinstance(pool, str) or pool not in tidepool_live.SHIELDED_POOLS:
            return None
        receiver, count, _ = tidepool_live.SHIELDED_POOLS[pool]
        index, value = note.get('outindex'), note.get('amountZat')
        confirmations = note.get('confirmations')
        if (receiver not in receivers or type(index) is not int or not 0 <= index < int(tx.get(count) or 0)
                or type(value) is not int or value <= 0 or type(confirmations) is not int or confirmations < 1
                or note.get('blockheight') != int(tx['blockHeight']) or (pool, index) in matches
                or note.get('change') is True or note.get('involvesWatchonly') is True):
            return None
        matches[pool, index] = value

    pools = {pool for pool, _ in matches}
    if len(pools) == 1 and sum(matches.values()) == amount:
        return pools.pop()
    return None


def inspect_order(inbound, requirements, receipt=None, get=tidepool_live.fetch):
    require(isinstance(inbound, str) and HASH.fullmatch(inbound.lower()),
            'Укажите TXID депозита Zcash mainnet (64 шестнадцатеричных символа).')
    inbound = inbound.lower()
    provider_url = MIDGARD + inbound.upper()
    entries = get(provider_url)['actions']
    actions = [
        entry for entry in entries if entry['type'] == 'refund' and entry['status'] == 'success'
        and any(leg['txID'].lower() == inbound for leg in entry['in'])
    ]
    checks = {
        'shielded': _check('Защищённое получение', 'Shielded receipt', 'unknown',
                           'Подтверждённый защищённый возврат не установлен.', 'Shielded receipt is undetermined.'),
        'received': _check('Получение подтверждено кошельком', 'Wallet receipt', 'unknown',
                           'Получение кошельком не подтверждено.', 'Wallet receipt is not confirmed.'),
        'provider-private': _check('Условия скрыты у провайдера', 'Provider disclosure', 'unknown',
                                   'Публичная запись о возврате пока не найдена.', 'No public refund record was found.'),
        'promise': _check('Сверка обещания', 'Promise audit', 'unknown',
                          'Для MAYA пока нет проверки подписанных обещаний.', 'Signed promise audit is currently Tidepool-only.'),
    }
    report = {'stage': 'refund', 'source': 'provider-action', 'provider': PROVIDER,
              'order': inbound, 'providerSource': provider_url, 'confirmedRefund': False, 'checks': checks}
    if not actions:
        return tidepool_live.evaluate(report, requirements)
    require(len(actions) == 1, 'MAYA returned multiple refund actions for this deposit.')
    action = actions[0]
    deposits = [leg for leg in action['in'] if leg['txID'].lower() == inbound]
    outs = [leg for leg in action['out'] if any(c['asset'] == NATIVE_ZEC for c in leg['coins'])]
    require(len(deposits) == len(outs) == 1, 'MAYA did not identify a unique native ZEC deposit and refund.')
    outbound = outs[0]
    txid = outbound['txID'].lower()
    require(HASH.fullmatch(txid) and txid != inbound, 'MAYA did not identify a distinct refund transaction.')
    deposit_amount, amount = _native_amount(deposits[0]), _native_amount(outbound)
    require(amount <= deposit_amount, 'The reported MAYA refund exceeds the native deposit.')
    address = outbound['address']
    receiver = zcash_addr.classify(address)
    require(receiver['valid'] and receiver['network'] == 'main' and receiver['kind'] != 'sprout',
            'MAYA did not report a supported Zcash mainnet recipient.')
    deposit, chain = get(SCAN + inbound), get(SCAN + txid)
    require(_block_height(chain, txid) >= _block_height(deposit, inbound), 'The Zcash refund predates its deposit.')
    require(sum(int(item['value']) == deposit_amount for item in deposit['outputs']) == 1,
            'The observer did not find an unambiguous output for the reported deposit amount.')

    report.update(refundTxid=txid, providerRefundZats=amount, refundTo=address, chainSource=SCAN + txid,
                  providerStatus='REFUND_REPORTED', depositTxids=[inbound], height=int(chain['blockHeight']),
                  blockHash=chain['blockHash'], confirmations=int(chain['confirmations']),
                  providerDisclosesRecipient=True, providerDisclosesAmount=True)
    checks['provider-private'] = _check(
        'Условия скрыты у провайдера', 'Provider disclosure', 'fail',
        'Midgard публикует адрес получателя и сумму.', 'Midgard publishes the recipient address and amount.',
    )
    targets = tidepool_live.public_refund_addresses(address, 'main')
    outputs = chain['outputs']
    require(isinstance(outputs, list), 'The observer did not return the transparent output list.')
    public = [item for item in outputs if item.get('address') in targets]
    if public:
        require(len(public) == 1 and int(public[0]['value']) == amount,
                'The public output does not match the unique recipient and amount reported by MAYA.')
        paid_to = public[0]['address']
        vout = confirmed_output(chain, txid, paid_to, amount)
        report.update(confirmedRefund=True, refundZats=amount, actualPool='transparent', vout=vout)
        checks['shielded'] = _check(
            'Защищённое получение', 'Shielded receipt', 'fail',
            'Возврат найден в открытом выходе Zcash.', 'The refund matched a transparent Zcash output.',
        )
        checks['received'] = tidepool_live.wallet_check(receipt, paid_to, txid, vout, amount, chain,
                                                       inbound, [inbound], network='main')
        report['outcomeMessage'] = refund_privacy.outcome_message(amount, 'main', checks['received']['state'])
    else:
        inflows = tidepool_live.shielded_inflows(chain, address, amount)
        if inflows:
            report.update(actualPool='shielded-candidate', shieldedPoolInflowsZats=inflows)
            checks['shielded'] = _check(
                'Защищённое получение', 'Shielded receipt', 'unknown',
                'Виден совместимый приток в защищённый пул. Получатель не подтверждён.',
                'A compatible shielded pool inflow is visible. The recipient is unverified.',
            )
        if receipt is not None:
            pool = _shielded_receipt_pool(receipt, address, chain, txid, amount, receiver['shieldedTypes'])
            if pool:
                report.update(confirmedRefund=True, actualPool=pool, refundZats=amount,
                              receiptEvidence='local-wallet-export')
                checks['shielded'] = _check(
                    'Защищённое получение', 'Shielded receipt', 'pass',
                    'Локальный экспорт кошелька совпал с возвратом и защищённым пулом.',
                    'The local wallet export matches the refund and the shielded pool.',
                )
            checks['received'] = _check(
                'Получение подтверждено кошельком', 'Wallet receipt', 'pass' if pool else 'fail',
                'Локальный экспорт совпал с адресом, суммой и блоком.' if pool
                else 'Локальный экспорт не подтверждает адрес, пул, сумму и блок возврата.',
                'The local export matches the recipient, amount and block.' if pool
                else 'The local export does not match the recipient, pool, amount and block.',
            )
    return tidepool_live.evaluate(report, requirements)
