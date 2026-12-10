# Прозрачный возврат 0,004 TAZ

10 декабря 2026 года Tidepool выдал подписанную котировку **70033178-1b04-4141-aac2-525affd7d724** на 500 000 zatoshi. На адрес заказа внесли 400 000. Провайдер принял неполный депозит, по окончании срока присвоил заказу `REFUNDED / PARTIAL_DEPOSIT` и отправил все 400 000 на указанный в котировке прозрачный адрес. Кошелёк получателя обнаружил расходуемый выход № 0 в блоке **4 720 905**. [Живой статус заказа](https://www.usetidepool.tech/v0/status?depositAddress=tmDJcnTm2yF3nmMVSADcvKzeGFpjY952B7A) · [Публичный список возвратов](https://www.usetidepool.tech/v0/explorer/swaps?chain=zec&status=REFUNDED&limit=100)

| Этап | Что проверить | Блок Zcash Testnet |
|---|---|---|
| [Депозит](https://api.testnet.cipherscan.app/api/tx/2afe58b3676af4ea22798a887663671985aec1ca1d32dfa931fc691187280fc4) | Выход № 0 на выданный для заказа адрес, 400 000 zatoshi | 4 720 896 |
| [Перевод в казначейство](https://api.testnet.cipherscan.app/api/tx/7762aed0a54d2e3e5aa1d1a11f7137b904672ec451a2db621bd0c1ce7a4842b5) | Тратит именно этот выход; 390 000 в казначейство и 10 000 комиссии | 4 720 898 |
| [Возврат](https://api.testnet.cipherscan.app/api/tx/86e7fe13deff6a5b99b729caac1b43cb6f238a86b1a5580992edcfaa69ffd27a) | Отдельная нативная транзакция. Адрес и 400 000 zatoshi выхода № 0 совпадают с котировкой и локальным кошельком | 4 720 905 |

**Повторная проверка без перевода средств.** Из каталога спринта выполните:

```sh
node probes/verify_quote.mjs evidence/tidepool/quote.json
python3 -B -m unittest discover -s probes -p 'test_tidepool_gate.py' -v
```

Для проверки по сети откройте живой статус заказа и найдите в `tidepool.explorer` запись `refund payout on Zcash Testnet`. В этом заказе соседняя запись с короткой меткой `refund` ведёт к операции NEAR. Сверьте нативный txid в независимом декодировании выше. Файлы `compact-*.json` фиксируют дополнительную проверку через `GetTransaction` и `GetBlock` на `testnet.zec.rocks:443`, включая совпадение txid внутри блока и скрипта выхода. [Схема статуса Tidepool](https://www.usetidepool.tech/docs/api-reference/get-execution-status) · [Правила подписи котировки](https://www.usetidepool.tech/docs/guides/verify-quote-signatures)

Подпись удостоверяет поля котировки. Статус и назначение исходящей транзакции сообщает провайдер по HTTPS. Сеть независимо подтверждает включение и прозрачный выход. [Снимок кошелька](wallet-receipt.json) фиксирует результат сканирования нашего получателя в момент прогона. Сами снимки JSON можно редактировать, поэтому для внешней проверки используйте и живые ссылки. Публично доступны адрес и сумма выхода, а API Tidepool дополнительно связывает их с исходным заказом. Этот результат относится к указанной операции тестовой сети.
