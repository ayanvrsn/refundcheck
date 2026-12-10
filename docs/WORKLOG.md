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

## Отклонения

- День 1, §7.7.12 и §22.3. [ZIP-316](https://zips.z.cash/zip-0316#metadata-items) требует отклонять адреса Revision 0 с MUST-understand metadata. ТЗ считает их валидными и ведёт к `UNSUPPORTED_UA_METADATA` по правилу §9.3.7. Нормативное отклонение ведёт к правилу §9.3.1 `UNSUPPORTED_ADDRESS`. Gate дня 1 приостановлен. Код и исходные доказательства на момент остановки сохранены в baseline.

## Открытые вопросы

- Подтвердить корректировку тестов и ожидаемого кода для недействительных адресов Revision 0 или согласовать отдельную поддержку Revision 2.
