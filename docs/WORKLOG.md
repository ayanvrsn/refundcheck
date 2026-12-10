# WORKLOG

## Журнал

## День 0 — 2026-12-10
Сделано: §20.0.
Команды:
- `shasum -a 256 -c SHA256SUMS` → exit 0, 19 OK.
- `python3 -B -m unittest discover -s probes -v` → exit 0, 29 OK.
- `python3 -B refund_check.py verify` → exit 0, 2 PASS.
Отклонения: нет.
Открытые вопросы: нет.
Коммит: 46d9050e277805cac569839cc63ec5a796400a1a Baseline before refund privacy (v1.0)

## День 1 — 2026-12-10
Сделано: §7.3–7.9, официальные векторы
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -v` → exit 0, 33 теста.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: a234063

## День 2 — 2026-12-10
Сделано: §7.10 и §16.2, классификация и генератор
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest probes.test_zcash_addr -v` → exit 0, 26 тестов.
- `python3 -B probes/make_fixtures.py` → exit 0, ожидается побайтная стабильность.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: a234063

## День 3 — 2026-12-10
Сделано: §8, §9, §15: реестр, вердикт и 4 dry-котировки
Команды:
- `env -u REFUNDCHECK_OFFLINE python3 -B -m probes.tidepool_address_probe` → exit 0, 4 HTTP 400.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: c47211f

## День 4 — 2026-12-10
Сделано: §10, §12 и §16.4–6
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -q` → exit 0, 88 тестов.
- `REFUNDCHECK_OFFLINE=1 python3 -B ../../work/refund-v11/matrix.py` → exit 0, 12 ожидаемых результатов.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: c47211f

## День 5 — 2026-12-10
Сделано: §21.1, сверка неизменности исходных файлов и полный набор P0
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B refund_check.py verify` → exit 0, 2 PASS.
- `shasum -a 256 -c SHA256SUMS` → 19 OK.
- `git diff --exit-code 46d9050 -- <исходные evidence и защищённые файлы>` → exit 0.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: 0d16a09

## День 6 — 2026-12-10
Сделано: §11, квитанция обещания и проверка audit
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes` → exit 0, 104 теста.
- Команда §11.9 создала фикстуру с TRANSPARENT_ADDRESS и quoteExpiredAtCreation=true.
- `REFUNDCHECK_OFFLINE=1 python3 -B refund_check.py audit --replay examples/tidepool-audit.json --wallet evidence/tidepool/wallet-receipt.json --promise examples/tidepool-promise.json --require received --require promise --json` → exit 0, PROMISE_WARNING_CONFIRMED.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: cdd286e

## День 7 — 2026-12-10
Сделано: §13–14, локальный сервер и UI пресетов
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -q` → exit 0, 112 тестов.
- `rg -n "innerHTML|outerHTML|insertAdjacentHTML|eval\\(|new Function|<script src" index.html` → exit 1, совпадений нет.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: 60b87ee

## День 8 — 2026-12-10
Сделано: §17–19 и §21.2, документация, CI и контрольные суммы
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -q` → exit 0, 115 тестов.
- `shasum -a 256 -c SHA256SUMS` → 25 OK.
- Все команды run из workflow выполнены локально — exit 0 каждого шага.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: 449aec9

## День 9 — 2026-12-10
Сделано: P2 и финальная проверка
Команды:
- `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -q` → exit 0, 119 тестов.
- Тот же набор в Docker с `--network none` → exit 0, 119 тестов на Python 3.9.25 и 3.12.16.
- `outputs/earlypay/scripts/node-run work/refund-v11/ui.cjs` → exit 0, 4 пресета, скачивание, 375 px, нет ошибок JS.
Отклонения: см. раздел «Отклонения».
Открытые вопросы: нет.
Коммит: 72bd673

## Отклонения

- День 1, §7.7.12 и §22.3. [ZIP-316](https://zips.z.cash/zip-0316#metadata-items) требует отклонять адреса Revision 0 с MUST-understand metadata. ТЗ считает их валидными и ведёт к `UNSUPPORTED_UA_METADATA` по правилу §9.3.7. Нормативное отклонение ведёт к правилу §9.3.1 `UNSUPPORTED_ADDRESS`. После разрешения Аяна реализован нормативный вариант. Gate дня 1 пройден.

- §7.7, §16.2. ZIP-316 Revision 0 также исключает UA только с прозрачным получателем. Такой адрес получает `UNSUPPORTED_ADDRESS`. Официальные векторы с размещёнными за пределами 0xFC неизвестными экспериментальными получателями разбираются по ZIP и векторам. TEX поддерживает HRP `tex` и `textest` по ZIP-320.
- §15.6. Все четыре dry-запроса завершились отказом HTTP 400. Для Tidepool допустимые по ZIP адреса Sapling, TEX и UA дают `PROVIDER_REJECTS_ADDRESS`, код выхода 1. Сценарий смешанного UA использует MAYA mainnet. Данные доказательств: `evidence/tidepool/refund-address-probe.json`.
- §21.1.6. Проверка исходных evidence выполняется по перечню файлов из baseline. Общий diff каталога evidence включает новый файл, обязательный по §15, и не может быть пустым одновременно с выполнением §15. Все исходные evidence и прочие защищённые файлы дают пустой diff.

## Открытые вопросы

Нет.
