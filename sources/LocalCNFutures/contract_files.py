"""Cross-platform contract parquet filename handling."""

from __future__ import annotations

import re
from pathlib import Path


EXCHANGE_SHORT_TO_ID = {
    "DCE": "DCE",
    "CZC": "CZCE",
    "INE": "INE",
    "SHF": "SHFE",
    "CFE": "CFFEX",
    "GFE": "GFEX",
}


_EXCHANGE_ID_TO_SHORT = {exchange: suffix for suffix, exchange in EXCHANGE_SHORT_TO_ID.items()}
_LISTED_CONTRACT_UID = re.compile(r"[A-Z]+\|F\|[A-Z0-9]+\|[0-9]+[A-Z]*")


def product_code_from_contract_uid(contract_uid: str) -> str:
    exchange, separator, remainder = contract_uid.partition("|F|")
    product, delimiter, month = remainder.partition("|")
    if (not separator or not delimiter or not product or not month
            or "|" in month or exchange not in _EXCHANGE_ID_TO_SHORT):
        raise ValueError("invalid LocalCNFutures settlement contract identity")
    return f"{product}.{_EXCHANGE_ID_TO_SHORT[exchange]}"


def portable_contract_filename(alias: str, suffix: str = ".parquet") -> str:
    """Return the Windows-safe filename used for newly generated data."""
    return f"{str(alias).replace('|', '_')}{suffix}"


def resolve_contract_parquet_path(folder: str | Path, alias: str) -> Path:
    """Return the canonical cross-platform path for a contract."""
    return Path(folder) / portable_contract_filename(alias)


def catalog_minute_contract_path(contract_uid: str) -> Path:
    """Use the Local Bundle's physical member, even when other sources list the contract."""
    from . import MINK_PRODUCT_DIR

    if (_LISTED_CONTRACT_UID.fullmatch(contract_uid) is None
            or contract_uid.split("|", 1)[0] not in _EXCHANGE_ID_TO_SHORT):
        raise ValueError(f"unsupported LocalCNFutures contract UID: {contract_uid}")
    return resolve_contract_parquet_path(MINK_PRODUCT_DIR, contract_uid)


def classifier_contract_uid(reference: str) -> str | None:
    """Resolve only this source's registered physical classifier leaf.

    A physical leaf is an exact contract selection, never a parent-product
    scope. Reuse the canonical UID validator without listing products or
    reading the underlying price file; staging still verifies its existence.
    """
    prefix = "Product/FuturesContract/CNFuturesContract/_products/"
    if not reference.startswith(prefix):
        return None
    uid = reference[len(prefix):]
    catalog_minute_contract_path(uid)
    return uid


def find_catalog_contract(contract_uid: str):
    """Resolve an explicitly selected Local contract without listing all products."""
    from .CNFutures import CNFuturesContract, term_contract_has_day_data

    if catalog_minute_contract_path(contract_uid).is_file() or term_contract_has_day_data(contract_uid):
        return CNFuturesContract(contract_uid)
    return None


def contract_alias_from_path(path: str | Path) -> str:
    return Path(path).stem.replace("_", "|")


def split_contract_product_month(product_month: str) -> tuple[str, str]:
    """Split exchange contract code into ``(product_id, contract_code)``.

    The contract code is intentionally "the rest after the first digit" so
    DCE month-average futures such as ``L2602F`` keep the ``2602F`` suffix.
    """

    text = str(product_month).strip().upper()
    first_digit = next((idx for idx, char in enumerate(text) if char.isdigit()), len(text))
    if first_digit == len(text):
        raise ValueError(f"contract code has no contract month: {product_month!r}")
    return text[:first_digit], text[first_digit:]


def contract_uid_from_exchange_contract(contract: str) -> str:
    """Convert ``L2602F.DCE``/``LC2605.GFE`` to Local contract UID."""

    text = str(contract).strip().upper()
    if "." not in text:
        raise ValueError(f"contract must include exchange suffix: {contract!r}")
    product_month, exchange_short = text.rsplit(".", 1)
    product_id, contract_code = split_contract_product_month(product_month)
    exchange_id = EXCHANGE_SHORT_TO_ID.get(exchange_short, exchange_short)
    return f"{exchange_id}|F|{product_id}|{contract_code}"
