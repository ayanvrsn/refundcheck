"""Evaluate refund privacy from address receivers and provider evidence."""

from datetime import datetime
from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit

from .zcash_addr import classify


ROOT = Path(__file__).resolve().parents[1]
CAN_LEVELS = ("verified-own-run", "observed-public-record", "documented")
_NETWORKS = {"main": "mainnet", "test": "testnet", "regtest": "regtest"}
_OUTPUT_POOLS = ("transparent", "sapling", "orchard")
_QUOTE_KINDS = ("transparent", "tex", "sapling", "unified")
_RECEIVER_TYPES = {
    "p2pkh": {"ru": "прозрачный P2PKH", "en": "transparent P2PKH"},
    "p2sh": {"ru": "прозрачный P2SH", "en": "transparent P2SH"},
    "sapling": {"ru": "Sapling", "en": "Sapling"},
    "orchard": {"ru": "Orchard", "en": "Orchard"},
    "unknown": {"ru": "неизвестный {typecode}", "en": "unknown {typecode}"},
}
_KIND_NAMES = {
    "transparent": {"ru": "прозрачный", "en": "transparent"},
    "tex": {"ru": "TEX", "en": "TEX"},
    "sapling": {"ru": "Sapling", "en": "Sapling"},
    "unified": {"ru": "единый (UA)", "en": "unified (UA)"},
}
_LEVEL_NAMES = {
    "verified-own-run": {"ru": "собственный прогон", "en": "own recorded run"},
    "observed-public-record": {"ru": "публичная историческая запись", "en": "public historical record"},
    "documented": {"ru": "документация провайдера", "en": "provider documentation"},
}
_MESSAGES = {
    "TRANSPARENT_ADDRESS": {
        "ru": "В этом заказе {provider} указан прозрачный адрес возврата. Если произойдёт возврат, адрес и сумма выхода будут видны в блокчейне.",
        "en": "This {provider} order uses a transparent refund address. If a refund happens, the output address and amount will be visible on-chain.",
    },
    "TEX_ADDRESS": {
        "ru": "Указан TEX-адрес (ZIP-320). Он принимает только прозрачные переводы, поэтому адрес и сумма возврата будут видны в блокчейне.",
        "en": "The refund address is a TEX address (ZIP-320). It only accepts transparent transfers, so the refund address and amount will be visible on-chain.",
    },
    "UA_TRANSPARENT_ONLY": {
        "ru": "Единый адрес содержит только прозрачных получателей. Адрес и сумма возврата будут видны в блокчейне.",
        "en": "The unified address contains only transparent receivers. The refund address and amount will be visible on-chain.",
    },
    "UA_TRANSPARENT_FALLBACK": {
        "ru": "Указан адрес с несколькими типами получателей ({receivers}). {provider} не отправляет возвраты в защищённые пулы этого адреса, поэтому возврат уйдёт прозрачному получателю и будет виден в блокчейне.",
        "en": "The address has several receiver types ({receivers}). {provider} does not send refunds to this address's shielded pools, so the refund will go to the transparent receiver and be visible on-chain.",
    },
    "PROVIDER_REJECTS_ADDRESS": {
        "ru": "{provider} не принимает адрес возврата такого типа ({kind}). Заказ с ним создать нельзя, поэтому приватный возврат обещать нельзя.",
        "en": "{provider} does not accept refund addresses of this type ({kind}). An order cannot be created with it, so a private refund cannot be promised.",
    },
    "SHIELDED_SUPPORTED": {
        "ru": "Адрес возврата защищённый ({receivers}). {provider} уже отправлял возвраты в этот пул (основание: {basis}). Адрес получателя не появится в открытых выходах транзакции. Изменение баланса защищённого пула остаётся публичным, а провайдер может показывать адрес и сумму в своём API.",
        "en": "The refund address is shielded ({receivers}). {provider} has already sent refunds to this pool (basis: {basis}). The recipient address will not appear in the transaction's transparent outputs. The shielded pool's value change stays public, and the provider may show the address and amount in its API.",
    },
    "PROVIDER_CAPABILITY_UNKNOWN": {
        "ru": "Адрес возврата защищённый ({receivers}), но нет подтверждения, что {provider} отправляет возвраты в этот пул. Окончательный ответ появится после транзакции возврата.",
        "en": "The refund address is shielded ({receivers}), but there is no evidence that {provider} sends refunds to this pool. The final answer will be known after the refund transaction.",
    },
    "UA_RECEIVER_CHOICE_UNKNOWN": {
        "ru": "Указан адрес с несколькими типами получателей ({receivers}). По одной котировке нельзя установить, какой выберет провайдер. Окончательный ответ появится после транзакции возврата.",
        "en": "The address has several receiver types ({receivers}). A quote alone cannot tell which one the provider will use. The final answer will be known after the refund transaction.",
    },
    "UNSUPPORTED_ADDRESS": {
        "ru": "Тип адреса возврата не распознан. Приватность возврата установить нельзя.",
        "en": "The refund address type is not recognised. Refund privacy cannot be determined.",
    },
    "UNSUPPORTED_UA_METADATA": {
        "ru": "Единый адрес содержит обязательные метаданные ({typecodes}), которые RefundCheck не поддерживает. Приватность возврата установить нельзя.",
        "en": "The unified address contains must-understand metadata ({typecodes}) that RefundCheck does not support. Refund privacy cannot be determined.",
    },
    "PROVIDER_CANNOT_SEND_SHIELDED": {
        "ru": "Адрес возврата содержит только защищённых получателей ({receivers}), а {provider} не отправляет возвраты в эти пулы. Возврат может не пройти или зависнуть.",
        "en": "The refund address contains only shielded receivers ({receivers}), and {provider} does not send refunds to these pools. The refund may fail or get stuck.",
    },
    "SPROUT_ADDRESS": {
        "ru": "Указан адрес Sprout. Пул Sprout больше не принимает новые средства, поэтому возврат на него не пройдёт.",
        "en": "This is a Sprout address. The Sprout pool no longer accepts new funds, so a refund to it will fail.",
    },
    "NETWORK_MISMATCH": {
        "ru": "Адрес возврата относится к сети {addressNetwork}, а {provider} работает в сети {providerNetwork}. Возврат может не дойти.",
        "en": "The refund address belongs to {addressNetwork}, but {provider} operates on {providerNetwork}. The refund may not arrive.",
    },
}


_HINTS = {
    "yes": {
        "ru": "Можно показать обещание приватного возврата с этой оговоркой. Окончательно его подтвердит audit после транзакции.",
        "en": "You may show a private-refund promise with this caveat. audit confirms it after the transaction.",
    },
    "no": {
        "ru": "Не показывайте обещание приватного возврата. Предупредите пользователя или остановите операцию, если он выбрал приватный возврат.",
        "en": "Do not show a private-refund promise. Warn the user, or stop if they chose a private refund.",
    },
    "unknown": {
        "ru": "Не показывайте обещание приватного возврата. Покажите нейтральное предупреждение и проверьте возврат командой audit после транзакции.",
        "en": "Do not show a private-refund promise. Show a neutral warning and check the refund with audit after the transaction.",
    },
    "risk": {
        "ru": "Остановите операцию: смените адрес возврата или провайдера.",
        "en": "Stop the operation: change the refund address or the provider.",
    },
}


_OUTCOME_MESSAGES = {
    "pass": {
        "ru": "Вернулись {amount} {unit}. Кошелёк подтвердил получение. В блокчейне видны адрес и сумма выхода.",
        "en": "{amount} {unit} was refunded. The wallet confirmed receipt. The output address and amount are visible on-chain.",
    },
    "unknown": {
        "ru": "Вернулись {amount} {unit}. Получение кошельком не подтверждено. В блокчейне видны адрес и сумма выхода.",
        "en": "{amount} {unit} was refunded. Wallet receipt is not confirmed. The output address and amount are visible on-chain.",
    },
    "fail": {
        "ru": "Вернулись {amount} {unit}. Запись кошелька не совпала с возвратом. В блокчейне видны адрес и сумма выхода.",
        "en": "{amount} {unit} was refunded. The wallet record does not match the refund. The output address and amount are visible on-chain.",
    },
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _local_evidence(value):
    if not _nonempty(value):
        return False
    path = Path(value)
    if path.is_absolute():
        return False
    try:
        resolved = (ROOT / path).resolve()
        return resolved.is_relative_to(ROOT) and resolved.is_file()
    except (OSError, RuntimeError, ValueError):
        return False


def _document_evidence(value):
    if not isinstance(value, dict):
        return False
    if not all(_nonempty(value.get(field)) for field in ("url", "quote", "retrievedAt")):
        return False
    url = value["url"]
    try:
        datetime.fromisoformat(value["retrievedAt"].replace("Z", "+00:00"))
        return url.startswith("https://") and bool(urlsplit(url).hostname)
    except ValueError:
        return False


def _validate_capability(capability, label):
    _require(isinstance(capability, dict), f"{label}: отсутствует описание возможности.")
    level = capability.get("level")
    _require(level in (*CAN_LEVELS, "unsupported", "unknown"), f"{label}: неизвестный уровень возможности.")
    evidence = capability.get("evidence")
    _require(isinstance(evidence, list) and isinstance(capability.get("note"), str),
             f"{label}: нужны список доказательств и текст примечания.")
    _require(all(_local_evidence(item) or _document_evidence(item) for item in evidence),
             f"{label}: доказательство должно быть файлом проекта или цитатой со ссылкой HTTPS.")
    if level in CAN_LEVELS[:2]:
        _require(any(isinstance(item, str) for item in evidence),
                 f"{label}: нужен существующий файл доказательства внутри проекта.")
    elif level == "documented":
        _require(any(isinstance(item, dict) for item in evidence),
                 f"{label}: нужна датированная цитата из документации со ссылкой HTTPS.")
    elif level == "unsupported":
        _require(bool(evidence), f"{label}: нужно доказательство отсутствия поддержки.")


def load_providers(path) -> dict:
    try:
        registry = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать реестр провайдеров: {exc}") from exc
    _require(isinstance(registry, dict) and registry.get("schema") == "refundcheck/providers/v1",
             "Неизвестная схема реестра провайдеров.")
    providers = registry.get("providers")
    _require(isinstance(providers, dict), "В реестре нет словаря провайдеров.")
    for name, provider in providers.items():
        _require(_nonempty(name) and isinstance(provider, dict), "Неверная запись провайдера.")
        _require(provider.get("network") in tuple(_NETWORKS), f"{name}: неизвестная сеть.")
        _require(type(provider.get("signedQuotes")) is bool, f"{name}: не указана поддержка подписанных котировок.")
        for field in ("label", "scopeNote"):
            values = provider.get(field)
            _require(isinstance(values, dict) and all(_nonempty(values.get(lang)) for lang in ("ru", "en")),
                     f"{name}: поле {field} должно содержать русский и английский текст.")
        for field, keys in (("refundOutputs", _OUTPUT_POOLS), ("quoteAccepts", _QUOTE_KINDS)):
            capabilities = provider.get(field)
            _require(isinstance(capabilities, dict), f"{name}: отсутствует поле {field}.")
            for key in keys:
                _validate_capability(capabilities.get(key), f"{name}.{field}.{key}")
        selection = provider.get("uaReceiverSelection")
        _validate_capability(selection, f"{name}.uaReceiverSelection")
        value = selection.get("value")
        _require(value in ("unknown", "shielded-preferred", "transparent-preferred"),
                 f"{name}: неизвестная политика выбора получателя UA.")
        _require(value == "unknown" or selection["level"] != "unknown",
                 f"{name}: у политики выбора получателя UA нет доказательств.")
    return providers


def providers_sha256(path) -> str:
    return sha256(Path(path).read_bytes()).hexdigest()


def compatible(info, provider_network):
    return provider_network == info["network"] or provider_network in info["alsoValidOn"]


def _basis(pool, capability):
    return {"pool": pool, "level": capability["level"], "evidence": list(capability["evidence"])}


def _decision(info, provider):
    kind = info["kind"]
    if not info["valid"] or kind == "unknown":
        return "unknown", "UNSUPPORTED_ADDRESS", []
    if not compatible(info, provider["network"]):
        return "risk", "NETWORK_MISMATCH", []
    if kind == "sprout":
        return "risk", "SPROUT_ADDRESS", []
    accepts = provider["quoteAccepts"][kind]
    if accepts["level"] == "unsupported":
        return "no", "PROVIDER_REJECTS_ADDRESS", [_basis(f"quote:{kind}", accepts)]
    outputs = provider["refundOutputs"]
    transparent = [_basis("transparent", outputs["transparent"])]
    if kind == "transparent":
        return "no", "TRANSPARENT_ADDRESS", transparent
    if kind == "tex":
        return "no", "TEX_ADDRESS", transparent
    if kind == "unified" and info["mustUnderstandTypecodes"]:
        return "unknown", "UNSUPPORTED_UA_METADATA", []
    shielded = info["shieldedTypes"]
    has_transparent = info["hasTransparent"]
    if not shielded:
        if has_transparent:
            return "no", "UA_TRANSPARENT_ONLY", transparent
        return "unknown", "UNSUPPORTED_ADDRESS", []
    mixed = has_transparent
    supports_all = all(outputs[pool]["level"] in CAN_LEVELS for pool in shielded)
    cannot_all = all(outputs[pool]["level"] == "unsupported" for pool in shielded)
    basis = [_basis(pool, outputs[pool]) for pool in shielded]
    if has_transparent:
        basis += transparent
    selection = provider["uaReceiverSelection"]
    known_selection = selection["level"] in CAN_LEVELS
    if has_transparent and (cannot_all or (known_selection and selection["value"] == "transparent-preferred")):
        return "no", "UA_TRANSPARENT_FALLBACK", basis
    if info["hasUnknownReceivers"]:
        return "unknown", "UA_RECEIVER_CHOICE_UNKNOWN", basis
    if accepts["level"] not in CAN_LEVELS:
        if mixed:
            return "unknown", "UA_RECEIVER_CHOICE_UNKNOWN", basis
        return "unknown", "PROVIDER_CAPABILITY_UNKNOWN", [_basis(f"quote:{kind}", accepts), *basis]
    if not mixed:
        if supports_all:
            return "yes", "SHIELDED_SUPPORTED", basis
        if cannot_all:
            return "risk", "PROVIDER_CANNOT_SEND_SHIELDED", basis
        return "unknown", "PROVIDER_CAPABILITY_UNKNOWN", basis
    if supports_all and selection["value"] == "shielded-preferred" and known_selection:
        return "yes", "SHIELDED_SUPPORTED", basis
    return "unknown", "UA_RECEIVER_CHOICE_UNKNOWN", basis


def _typecode(number):
    return f"0x{number:02X}"


def _basis_text(entry, lang):
    level = entry["level"]
    evidence = next((item for item in entry["evidence"] if isinstance(item, str)), None)
    if evidence is None:
        evidence = entry["evidence"][0]["url"]
    return f"{_LEVEL_NAMES[level][lang]}: {evidence}"


def _user_message(code, info, provider, basis, lang):
    receivers = ", ".join(
        _RECEIVER_TYPES[item["type"]][lang].format(typecode=_typecode(item["typecode"]))
        for item in sorted(info["receivers"], key=lambda item: item["typecode"])
    )
    evidence = "; ".join(
        _basis_text(entry, lang) for entry in basis
        if entry["pool"] in info["shieldedTypes"] and entry["level"] in CAN_LEVELS
    )
    return _MESSAGES[code][lang].format(
        provider=provider["label"][lang],
        receivers=receivers,
        kind=_KIND_NAMES.get(info["kind"], {}).get(lang),
        addressNetwork=_NETWORKS.get(info["network"]),
        providerNetwork=_NETWORKS[provider["network"]],
        typecodes=", ".join(_typecode(number) for number in info["mustUnderstandTypecodes"]),
        basis=evidence,
    )


def verdict(address: str, provider_id: str, providers: dict) -> dict:
    if provider_id not in providers:
        raise ValueError(f"Неизвестный провайдер: {provider_id}")
    provider = providers[provider_id]
    info = classify(address)
    result, code, basis = _decision(info, provider)
    return {
        "schema": "refundcheck/refund-privacy/v1",
        "canPromisePrivateRefund": result,
        "code": code,
        "provider": {"id": provider_id, "label": provider["label"]["ru"], "network": provider["network"]},
        "refundTo": address,
        "address": info,
        "basis": basis,
        "userMessage": {lang: _user_message(code, info, provider, basis, lang) for lang in ("ru", "en")},
        "developerHint": dict(_HINTS[result]),
        "finalAnswerAfterRefund": result == "unknown",
    }


def format_amount(amount_zat: int, network: str, lang: str) -> str:
    amount = Decimal(amount_zat)
    with localcontext() as context:
        context.prec = max(context.prec, len(amount.as_tuple().digits))
        text = format((amount / Decimal(10**8)).normalize(), "f")
    return text.replace(".", ",") if lang == "ru" else text


def outcome_message(amount_zat: int, network: str, received_state: str) -> dict:
    unit = {"test": "TAZ", "main": "ZEC", "regtest": "ZEC (regtest)"}[network]
    return {
        lang: template.format(amount=format_amount(amount_zat, network, lang), unit=unit)
        for lang, template in _OUTCOME_MESSAGES[received_state].items()
    }
