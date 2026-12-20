# RefundCheck

Локальный тест для интеграций Zcash. До депозита проверяет подписанную котировку Tidepool и предупреждает, будет ли возврат прозрачным. После отмены находит исходящий возврат по депозитному адресу заказа, сверяет его с независимым узлом Zcash Testnet и, при наличии, с записью получающего кошелька. Отдельный экран сравнивает контрольные прогоны Tidepool и MAYAChain.

## Zcash Build Weekend 2026

**Category VI — Developer Tools & Infrastructure**
**Developer:** Ayan Abilbek · [English walkthrough](README.en.md)

RefundCheck gives wallet and swap developers three separate answers: did the wallet record a receipt, was the return output shielded on-chain, and did the provider keep the refund details private? A shielded output is not proof of confidentiality across the whole integration.

### What Refund Desk answers

A support operator can distinguish a provider-reported return from a verified wallet receipt and choose the next action. **Recorded MAYA regtest** checks public and wallet evidence from a saved run. **Review your case offline** accepts a small JSON with the provider's reported status and both amounts, then recommends what to verify next. Matching inputs are not proof of receipt, and the import never evaluates privacy. The shareable handoff includes no addresses, transaction IDs or amounts.

### Judge quickstart

Use the full public commit SHA referenced in the submission. From that checkout, with Python 3.9+ and Node.js 18+:

```sh
REFUNDCHECK_OFFLINE=1 python3 refund_check.py serve
```

Open the local URL printed in the terminal. Use **Refund Desk** to compare **No wallet receipt**, **Matching receipt** and **Amount mismatch**. Then, in **Examples**, replay the recorded MAYA regtest refund. With the default policy it passes, because the output is shielded and the wallet recorded receipt. The side-by-side comparison shows the same evidence failing the stricter provider-confidentiality policy. The checkbox chooses which result is used for the JSON export. This is an offline replay of a recorded case, not a live payment, a claim about all mainnet refunds, or a guarantee of anonymity.

Next, open **Review your case offline** → **Try a separate synthetic case**. The fictional Zcash swap reports 0.025 ZEC refunded, but the wallet observation says 0.0235 ZEC. The next action is to reconcile the amount and keep the case open. Change `walletReceivedZat` to `2500000` and choose **Triage case**: the amounts now match, but the recommendation is still to verify the original wallet record before closing. See the [input format and trust limits](docs/REFUND-DESK.md).

CLI fallbacks from the same checkout:

```sh
REFUNDCHECK_OFFLINE=1 python3 refund_check.py demo --preset refund-replay --json
REFUNDCHECK_OFFLINE=1 python3 refund_check.py demo --preset transparent-quote --json
```

The first replays a recorded Tidepool Testnet refund; the second is a separate, unfunded quote and intentionally exits with code 1 to signal the transparent address. Neither creates a transaction. The optional wallet receipt is a local observation, not proof of key ownership.

### Wallet tools

- **Developer decision (JSON):** copy a redacted recorded-regtest result. The [release gate](release_gate/README.md) checks whether an expected result changes between versions.
- **Wallets / Кошельки:** compare details shown in Zingo PC, Unstoppable Wallet or another wallet. It is a [manual offline check](docs/wallet-compatibility.md), not native wallet integration or proof of private receipt.

### Prior work and AI assistance

The [pre-event public prototype](https://github.com/ayanvrsn/refundcheck/commit/f040e1807c36fbdfb9a7346f05ed22ea385ac650) already included the CLI, local web app, Tidepool quote checks and recorded examples. This build adds interactive replay checks, a developer-facing Python integration interface, and Refund Desk with offline import and a separate synthetic support case. RefundCheck uses Tidepool, MAYAChain and Zcash nodes as external sources. AI assistants contributed to implementation, tests, documentation and demo preparation.

[Competition rules](https://buildz.cash/#rules) · [README template](https://buildz.cash/guides/PROJECT-README-TEMPLATE.md)

## Установка через Homebrew

```sh
brew install ayanvrsn/refundcheck/refundcheck
refundcheck --version
refundcheck demo
refundcheck demo --preset refund-replay --json
```

Сохранённые сценарии работают без браузера и сети. Отдельный пресет сохраняет коды выхода 0, 1 и 2.

Справка и примеры доступны через `refundcheck preflight --help`, `refundcheck audit --help` и `refundcheck demo --help`. Для подписанного заказа `refundcheck audit --promise promise.json --wallet receipt.json` берёт адрес из обещания. Явно переданный адрес или снимок `--replay` должны относиться к тому же заказу.

## Можно ли обещать приватный возврат

Кошелёк хочет показать пользователю «Если обмен не состоится, средства вернутся на защищённый адрес». RefundCheck проверяет, можно ли дать это обещание до отправки денег.

| Сценарий | Ожидаемый результат | Команда CLI |
|---|---|---|
| S1. Прозрачный адрес в подписанной котировке Tidepool | `no` · `TRANSPARENT_ADDRESS` | `python3 refund_check.py preflight --quote examples/new-unfunded-quote.json --require shielded --json` |
| S2. Возврат после отмены, с квитанцией и обещанием | Вернулись 0,004 TAZ. Кошелёк подтвердил получение. В блокчейне видны адрес и сумма выхода. `PROMISE_WARNING_CONFIRMED` | `python3 refund_check.py audit --replay examples/tidepool-audit.json --wallet evidence/tidepool/wallet-receipt.json --promise examples/tidepool-promise.json --require received --require promise --json` |
| S3. UA с несколькими получателями | `unknown` · `UA_RECEIVER_CHOICE_UNKNOWN` | `python3 refund_check.py preflight --provider maya-mainnet --refund-to "$(python3 -c 'import json; print(json.load(open("examples/fixtures/addresses.json"))["addresses"]["ua-main-t-s-o"])')" --require shielded --json` |
| S4. Sapling-возврат MAYA в regtest | `yes` · `SHIELDED_SUPPORTED` | `python3 refund_check.py preflight --provider maya-regtest --refund-to "$(python3 -c 'import json; print(json.load(open("evidence/maya/order.json"))["destination"])')" --require shielded --json` |

| Вердикт | Действие кошелька | Код выхода с `--require shielded` |
|---|---|---|
| `yes` | Можно показать обещание приватного возврата с этой оговоркой. Окончательно его подтвердит audit после транзакции. | 0 |
| `no` | Не показывайте обещание приватного возврата. Предупредите пользователя или остановите операцию, если он выбрал приватный возврат. | 1 |
| `unknown` | Не показывайте обещание приватного возврата. Покажите нейтральное предупреждение и проверьте возврат командой audit после транзакции. | 2 |
| `risk` | Остановите операцию: смените адрес возврата или провайдера. | 1 |

```sh
python3 refund_check.py preflight --quote quote.json --require shielded --json --promise-out promise.json
# 0 — можно обещать; 1 — нельзя (предупредить или остановить); 2 — не установлено
```

Объект `refundPrivacy` из отчёта S1.

```json
{
  "schema": "refundcheck/refund-privacy/v1",
  "canPromisePrivateRefund": "no",
  "code": "TRANSPARENT_ADDRESS",
  "provider": {
    "id": "tidepool-testnet",
    "label": "Tidepool Testnet",
    "network": "test"
  },
  "refundTo": "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x",
  "address": {
    "input": "tmCUcKPic7uE55G5mdFvnBR4bcMdNX1xk5x",
    "valid": true,
    "error": null,
    "kind": "transparent",
    "network": "test",
    "alsoValidOn": [
      "regtest"
    ],
    "receivers": [
      {
        "type": "p2pkh",
        "typecode": 0
      }
    ],
    "hasTransparent": true,
    "hasShielded": false,
    "shieldedTypes": [],
    "hasUnknownReceivers": false,
    "metadataTypecodes": [],
    "mustUnderstandTypecodes": []
  },
  "basis": [
    {
      "pool": "transparent",
      "level": "verified-own-run",
      "evidence": [
        "evidence/tidepool/observer-refund.json",
        "evidence/tidepool/wallet-receipt.json"
      ]
    }
  ],
  "userMessage": {
    "ru": "В этом заказе Tidepool Testnet указан прозрачный адрес возврата. Если произойдёт возврат, адрес и сумма выхода будут видны в блокчейне.",
    "en": "This Tidepool Testnet order uses a transparent refund address. If a refund happens, the output address and amount will be visible on-chain."
  },
  "developerHint": {
    "ru": "Не показывайте обещание приватного возврата. Предупредите пользователя или остановите операцию, если он выбрал приватный возврат.",
    "en": "Do not show a private-refund promise. Warn the user, or stop if they chose a private refund."
  },
  "finalAnswerAfterRefund": false
}
```

Тип адреса не даёт ответа сам по себе. Вердикт учитывает получателей адреса возврата и подтверждённые возможности выбранного провайдера, записанные вместе с доказательствами в [реестре провайдеров](providers.json).

**Ограничения.** На Tidepool проверен только прозрачный возврат. Основания для `yes` у MAYAChain зависят от сети. Для regtest это собственный прогон на v1.129.0, для mainnet — публичная историческая запись. Для UA с несколькими получателями без документированной политики выбора окончательный ответ возможен только после возврата. Файл [примера обещания](examples/tidepool-promise.json) создан задним числом по сохранённой котировке для демонстрации проверки.

Tidepool отклонил UA в пробной котировке. S3 использует MAYAChain mainnet и не требует создания заказа. [Пробные запросы](evidence/tidepool/refund-address-probe.json)

## Проверить за пять минут

Требуются Python 3.9+ и Node.js 18+ для Ed25519. Установка пакетов не нужна. Если исполняемого файла Node.js нет в `PATH`, задайте его абсолютный путь через `REFUND_NODE`. Из каталога проекта запустите `python3 refund_check.py serve` и откройте [RefundCheck](http://127.0.0.1:4325/).

1. Во вкладке «Проверить заказ» выберите источник и введите свой депозитный адрес, адрес возврата или загрузите подписанную котировку. Готовый офлайн-сценарий можно запустить во вкладке «Примеры».
2. Для своего заказа выберите **Мой заказ по депозитному адресу** и вставьте публичный `quote.depositAddress`. Это адрес депозита, который назначил Tidepool, а не адрес вашего кошелька или UUID. Можно также загрузить подписанный ответ `/v0/quote` в формате JSON. Для файла проверка до депозита работает офлайн. В частности, предоставленный файл сам по себе не доказывает, какие данные доступны в публичном API.
3. После возврата выберите **После обмена** и тот же депозитный адрес. Возвращаемая сумма определяется из терминального ответа обменника, без привязки к демо-сумме. Проверяются исходные депозиты, отдельная помеченная провайдером выплата Zcash, точная сумма и адрес её подтверждённого выхода. Без файла кошелька результат получения остаётся «Не установлено».
4. Добавьте локальный экспорт `gettransaction REFUND_TXID` (zecd) или квитанцию `zcash-wallet-observation/v1`. Нужны txid, совпадающий blockhash, подтверждения, строка получения с адресом, индексом выхода и суммой. Экспорт не передаётся Tidepool или обозревателю. Владение приватным ключом независимо от владельца файла такая проверка не доказывает.

[Два проверенных примера](http://127.0.0.1:4325/#examples) · [Мост Tidepool и поддерживаемые адреса](https://www.usetidepool.tech/docs/guides/bridge-zcash-testnet)

На этапе «После обмена» загрузите `promise.json`, чтобы взять депозитный адрес из файла и сверить записанный вердикт с подписанной котировкой и возвратом. Дата создания файла и ID провайдера не подписаны. Если исходный реестр провайдера отличается от текущего, исторический вердикт остаётся неподтверждённым.

## MAYAChain mainnet

Кнопка **EN / RU** переключает язык сайта. Во вкладке «После обмена» выберите **MAYAChain mainnet** и укажите TXID исходного депозита Zcash. Аудит сопоставит запись о возврате нативного ZEC в Midgard с подтверждёнными транзакциями депозита и возврата. Приток в Sapling, Orchard и Ironwood отображается отдельно. Сам по себе приток оставляет статус получения неопределённым.

```sh
refundcheck audit --provider maya-mainnet --inbound-txid "$INBOUND_TXID" --json
```

Для прозрачного выхода подходит JSON `gettransaction`. Для защищённого возврата сохраните локальный экспорт записей получателя:

```sh
zcash-cli z_listreceivedbyaddress "$REFUND_ADDRESS" 1 |
  jq --arg address "$REFUND_ADDRESS" --arg blockHash "$REFUND_BLOCK_HASH" '{
    schema: "refundcheck/shielded-wallet/v1", address: $address, blockHash: $blockHash,
    notes: map({pool, txid, outindex, amountZat, confirmations, blockheight, change})
  }' > receipt.json
refundcheck audit --provider maya-mainnet --inbound-txid "$INBOUND_TXID" \
  --wallet receipt.json --require received --json
```

Для `REFUND_BLOCK_HASH` возьмите хеш блока возврата из своего узла. Аудит сверяет адрес, пул, индексы записей, сумму и блок. Экспорт остаётся локальным, без ключей и memo. Для Ironwood в экспорте должен быть явно указан этот пул. Подписанные обещания и повтор сохранённых API-ответов доступны для Tidepool Testnet.

## CLI и проверка релиза

```sh
# Офлайн-пример. Прозрачный маршрут возвращает код 1.
python3 refund_check.py demo --preset transparent-quote

# Любая поддержанная подписанная котировка или существующий заказ
python3 refund_check.py preflight --quote quote.json --require shielded
python3 refund_check.py preflight --deposit-address "$DEPOSIT_ADDRESS" --json

# Проверьте свой заказ. Депозитный адрес берётся из файла обещания.
python3 refund_check.py audit --promise promise.json \
  --wallet receipt.json --require received --require promise --save run.json

# Повтор без сети, с проверкой подписи и связей между источниками
python3 refund_check.py audit --replay run.json --wallet receipt.json --require received
python3 refund_check.py verify --case maya --require shielded --require received

# Проверка параметров и сверка обещания по сохранённым данным
python3 refund_check.py preflight --provider maya-mainnet --refund-to "$(python3 -c 'import json; print(json.load(open("examples/fixtures/addresses.json"))["addresses"]["ua-main-t-s-o"])')" --require shielded --json
python3 refund_check.py preflight --provider maya-regtest --refund-to "$(python3 -c 'import json; print(json.load(open("evidence/maya/order.json"))["destination"])')" --require shielded --json
python3 refund_check.py audit --replay examples/tidepool-audit.json --wallet evidence/tidepool/wallet-receipt.json --promise examples/tidepool-promise.json --require received --require promise --json
```

Ключ `--require` можно задать несколько раз. `shielded` проверяет тип ожидаемого или фактического возвратного выхода. `provider-private` оценивает раскрытие адреса или условий в проверенном публичном ответе провайдера. `received` требует совпадающую запись получателя. Коды выхода: **0** — все выбранные требования выполнены (без требований — информационный отчёт), **1** — выявлено нарушение, **2** — не хватает данных, ошибочен ввод или недоступен источник. При нарушении одного и неопределённости другого требования приоритет имеет код 1. В JSON каждый результат остаётся отдельным. Для просроченной котировки отчёт показывает исторические условия.

`--save` создаёт отдельный новый файл с публичными ответами; локальную квитанцию передают при повторе отдельно. [Готовый workflow GitHub Actions](.github/workflows/refund-policy.yml) рассчитан на размещение этого каталога в корне репозитория. На push/PR проверяются снимки двух возвратов, получение в Sapling для маршрута MAYA, совпадение кошелька для Tidepool и обязательное отклонение прозрачного маршрута при политике `shielded`. CI не создаёт обменов и работает с сохранёнными данными.

**Область поддержки Tidepool.** Поддерживается нативный TAZ с депозитом и возвратом на исходной цепочке. Для неподдержанного типа адреса подписанная котировка не получит положительного заключения о защищённости. Для статуса SUCCESS возврат излишка не считается отменой. Если API не указывает однозначный нативный исходящий txid или независимый узел его ещё не подтвердил, проверка остаётся незавершённой. Источник статуса и наблюдатель узнают запрошенные публичные идентификаторы; условия в публичном ответе может прочитать обладатель депозитного адреса. Ключи, recovery phrase и viewing key не нужны. Режим `--refund-to` оценивает переданный адрес и выбранного провайдера без проверки подписи котировки.

**Приёмка новой интеграции.** Помимо завершённого заказа на 500 000 затоши проверен [отдельный подписанный заказ](examples/new-unfunded-quote.json) на 475 000 затоши. В момент проверки провайдер сообщал PENDING_DEPOSIT. Инструмент определил несовместимость с требованием защищённого возврата до отправки средств. Новый полный денежный цикл по этому заказу не запускался.

## Результаты спринта

| | Tidepool | MAYAChain |
|---|---|---|
| Контур | Публичная сеть Zcash Testnet | Настоящий MAYANode и Bifrost в локальном mocknet, Zcash regtest |
| Причина | Внесено 0,004 TAZ из 0,005 TAZ, истёк дедлайн | ZEC → MAYA.CACAO, условие по цене не выполнилось, событие refund с кодом 108 |
| Депозит | 400 000 затоши | 40 390 000 затоши |
| Получено кошельком | 400 000 затоши, прозрачный выход №0 | 40 305 000 затоши, одна расшифрованная Sapling-нота |
| Блок Zcash | 4 720 905 | 1 350 |
| Как увидит внешний наблюдатель | Открыто видны сумма и адрес возвратного выхода | Прозрачный выход — сдача казначейству. Публичный чистый приток в пул Sapling составляет 40 305 000 затоши. Ответ MAYA связывает сумму и адрес получателя с заказом. |

Три уровня наблюдения нужно оценивать отдельно. Приток в пул сам по себе не устанавливает стоимость отдельной зашифрованной ноты. В опыте MAYA величины совпали. Получение установлено по расшифрованной ноте для принадлежащего тестовому кошельку адреса, в той же транзакции, которую указал обменник.

- [Данные прогона Tidepool и публичные ссылки](evidence/tidepool/README.md)
- [Заказ MAYA](evidence/maya/order.json) · [событие отмены](evidence/maya/maya-refund-event.json) · [запланированный и подписанный возврат](evidence/maya/maya-status.json) · [сырые байты и включение в блок отдельного узла](evidence/maya/observer-refund.json) · [результат локальной расшифровки](evidence/maya/wallet-and-observer.json)
- [Проверки и интерфейс наблюдателя для регтеста](probes/README.md)

## Версии и границы доверия

Для целевого `v1.135.2` штатная сборка симуляции остановилась на недоступном приватном модуле TSS. Публичный CI этой версии содержит отдельные записи успешных возвратов. Они не включены в зачёт собственной пары. [Блокер](evidence/maya-build.json) · [CI upstream](https://gitlab.com/mayachain/mayanode/-/jobs/17642836171).

Собственный защищённый прогон выполнен из **официального тега v1.129.0**, Git commit `6d8d6bf1012a87da0915b64867b970408970d040`, с доступной библиотекой подписи. Стенд сокращён до нужных узлов и пулов. Заказ сформировал штатный `NewZECRefundActor(BaseAsset, Sapling)`; расчёт, подписание и отправку выполнил сам обменник. Первоначальная попытка с назначением BTC оказалась пропущена из-за ограничения длины memo и не засчитана. Путь возврата в mainnet и собственный запуск v1.135.2 этим не доказаны. [Исходник актора использованного релиза](https://gitlab.com/mayachain/mayanode/-/blob/v1.129.0/test/simulation/actors/zec_refund.go).

Общедоступный исторический [возврат MAYA в mainnet](evidence/maya-historical.json) проверялся только на чтение и не входит в два прогона. Никаких mainnet-средств для опыта не использовалось.

Запись котировки Tidepool проверяется по ключу провайдера; последующий статус был получен по HTTPS. Локальный файл квитанции фиксирует наблюдение при запуске, а не переносимое криптографическое доказательство владения. Офлайн-проверка сопоставляет сохранённые артефакты и не заменяет независимый повтор прогона. Приватные ключи, фразы и открывающие данные Sapling в пакет не включены.
