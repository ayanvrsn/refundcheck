# RefundCheck 1.1.0

P0 и P1 пройдены по функциональным критериям. Буквальное требование пустого diff всего каталога evidence в §21.1.6 расходится с обязательным новым снимком §15. Все исходные защищённые файлы совпадают с baseline. Реализованы P2-1 (кандидат на shielded-возврат), P2-2 (скачивание обещания) и P2-3 (`--lang en`).

## Приёмка

Команды выполнялись из корня RefundCheck. `BASE` — `46d9050`. Матрица §12.4 запускала отдельную CLI-команду на каждый случай.

| Пункт | Команда или проверка | Результат |
|---|---|---|
| §21.1.1, §21.2.6 | `shasum -a 256 -c SHA256SUMS` | exit 0, 25 OK |
| §21.1.2, §21.2.2 | `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -q` | exit 0, 119 тестов |
| §21.1.3 | `python3 -B refund_check.py verify` | exit 0, два PASS |
| §21.1.4, §21.2.1 | `REFUNDCHECK_OFFLINE=1 python3 -B ../../work/refund-v11/matrix.py` и `REFUNDCHECK_OFFLINE=1 python3 -B -m unittest discover -s probes -p test_cli.py -v` | exit 0 у проверок, отдельных CLI по матрице — 0/1/2 |
| §21.1.5, §21.2.4 | все команды `run` прежнего и текущего workflow, включая `python3 refund_check.py verify --case maya --require shielded --require received` | exit 0 у шагов, 1 и 2 ожидаются в отрицательных примерах |
| §21.1.6 | `git diff --exit-code 46d9050 -- $(git ls-tree -r --name-only 46d9050 evidence) examples/new-unfunded-quote.json examples/tidepool-audit.json probes/test_live_orders.py probes/test_maya_gate.py probes/test_tidepool_gate.py probes/tidepool_gate.py probes/maya_gate.py probes/verify_quote.mjs probes/maya_wallet.go probes/observe_maya.py` | exit 0, исходные файлы совпадают. Полный diff evidence включает обязательный снимок §15 |
| §21.1.7 | `test ! -e probes/__init__.py` | exit 0 |
| §21.1.8–9 | Поиск запрещённого синтаксиса и запуск тестов на Python 3.9 и 3.12 в контейнерах с `--network none` | Поиск exit 1 без совпадений. Оба запуска exit 0, по 119 тестов |
| §21.2.3 | `rg -n 'innerHTML\|outerHTML\|insertAdjacentHTML\|eval\(\|new Function\|<script src' index.html` с регулярным выражением фигурирующим в журнале | exit 1, совпадений нет |
| §21.2.5 | Проверка `README.md`, `README.en.md`, `CHANGELOG.md`, `docs/DEMO.md` | файлы и разделы на месте |
| §21.2.7 | `python3 -B refund_check.py preflight --quote evidence/tidepool/quote.json --promise-out examples/tidepool-promise.json` | exit 2 по сроку котировки, файл создан и успешно проверен через replay |

Браузерный прогон проверил четыре пресета, скачивание `promise.json` и ширину 375 px. Внешний GitHub Actions запуск не проводился. Новый сетевой возврат MAYA не выполнялся. Опциональный shielded-candidate проверен синтетическими данными.

## Tidepool

`env -u REFUNDCHECK_OFFLINE python3 -B -m probes.tidepool_address_probe` → exit 0. Только dry-котировки.

| Фикстура | Ответ | Реестр |
|---|---|---|
| sapling-test | HTTP 400, rejected | unsupported |
| ua-test-t-s-o | HTTP 400, rejected | unsupported |
| ua-test-s-o | HTTP 400, rejected | unsupported |
| tex-test | HTTP 400, rejected | unsupported |

## Отклонения

- §7.7 и §16.2. Адреса Revision 0 с MUST-understand metadata или единственным прозрачным типом отклоняются по ZIP‑316. Вердикт `unknown / UNSUPPORTED_ADDRESS`. Неизвестные экспериментальные получатели читаются по официальным векторам. ZIP‑320 определяет TEX для mainnet и testnet.
- §15.6. Пресет S3 использует смешанный UA и MAYA mainnet. Tidepool отвергает этот тип адресов до принятия котировки.
- §21.1.6. Снимок исследования добавлен по §15. Никакие исходные доказательства и тесты из запретного перечня не менялись.

Открытых вопросов нет.

## Файлы

```text
 .github/workflows/refund-policy.yml         |  28 ++-
 CHANGELOG.md                                |  22 ++
 README.en.md                                | 159 ++++++++++++
 README.md                                   |  93 ++++++-
 SHA256SUMS                                  |   6 +
 docs/DEMO.md                                |  47 ++++
 docs/WORKLOG.md                             | 108 ++++++++
 evidence/tidepool/refund-address-probe.json |  44 ++++
 examples/fixtures/addresses.json            |  26 ++
 examples/tidepool-promise.json              |  67 +++++
 index.html                                  | 147 ++++++++++-
 probes/README.md                            |   7 +
 probes/make_fixtures.py                     |  82 ++++++
 probes/promise.py                           | 116 +++++++++
 probes/refund_privacy.py                    | 340 +++++++++++++++++++++++++
 probes/test_cli.py                          | 121 +++++++++
 probes/test_preflight_privacy.py            |  77 ++++++
 probes/test_promise.py                      | 231 +++++++++++++++++
 probes/test_refund_privacy.py               | 205 +++++++++++++++
 probes/test_server.py                       | 104 ++++++++
 probes/test_zcash_addr.py                   | 265 +++++++++++++++++++
 probes/tidepool_address_probe.py            | 121 +++++++++
 probes/tidepool_live.py                     | 144 +++++++++--
 probes/vectors/SOURCE.md                    |  10 +
 probes/vectors/f4jumble.json                |  12 +
 probes/vectors/unified_address.json         |  64 +++++
 probes/zcash_addr.py                        | 377 ++++++++++++++++++++++++++++
 providers.json                              | 195 ++++++++++++++
 refund_check.py                             | 114 +++++++--
 29 files changed, 3274 insertions(+), 58 deletions(-)
```
