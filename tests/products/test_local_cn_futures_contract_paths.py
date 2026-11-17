from pathlib import Path
from types import SimpleNamespace

import pytest

from sources.LocalCNFutures.CNFutures import (
    _contract_data_path,
    _resolve_contract_reference,
    _resolve_product_reference,
)
from sources.LocalCNFutures.contract_files import (
    contract_alias_from_path,
    catalog_minute_contract_path,
    find_catalog_contract,
    portable_contract_filename,
    resolve_contract_parquet_path,
    split_contract_product_month,
)


def test_contract_data_path_reads_canonical_filename(tmp_path: Path):
    safe_path = tmp_path / "GFEX_F_PT_2606.parquet"
    safe_path.touch()

    assert _contract_data_path(str(tmp_path), "GFEX|F|PT|2606") == str(safe_path)


def test_contract_file_helpers_use_only_canonical_semantics(tmp_path: Path):
    alias = "DCE|F|BZ|2603"
    canonical_path = tmp_path / portable_contract_filename(alias)

    assert portable_contract_filename(alias) == "DCE_F_BZ_2603.parquet"
    assert resolve_contract_parquet_path(tmp_path, alias) == canonical_path
    assert contract_alias_from_path(canonical_path) == alias


def test_contract_file_helpers_keep_alpha_contract_suffix(tmp_path: Path):
    alias = "DCE|F|L|2605F"
    canonical_path = tmp_path / portable_contract_filename(alias)

    assert split_contract_product_month("L2605F") == ("L", "2605F")
    assert portable_contract_filename(alias) == "DCE_F_L_2605F.parquet"
    assert resolve_contract_parquet_path(tmp_path, alias) == canonical_path
    assert contract_alias_from_path(canonical_path) == alias


def test_local_contract_reference_resolver_accepts_exchange_and_uid_forms():
    assert _resolve_contract_reference("A2605.DCE") == "DCE|F|A|2605"
    assert _resolve_contract_reference("DCE|F|A|2605") == "DCE|F|A|2605"
    assert _resolve_contract_reference("A2605") is None


def test_local_product_reference_resolver_returns_canonical_product_name():
    assert _resolve_product_reference("A.DCE") == "A.DCE"


def test_catalog_contract_cannot_use_another_bundles_minute_file(tmp_path, monkeypatch):
    from sources import LocalCNFutures
    from sources.LocalCNFutures import CNFutures
    from tools.data.providers import DataProviderProductTS
    from server.modules.shared import price_services

    uid = "CFFEX|F|T|2403"
    other_file = tmp_path / "third-party.parquet"
    other_file.touch()
    local_dir = tmp_path / "local"
    local_dir.mkdir()
    monkeypatch.setattr(LocalCNFutures, "MINK_PRODUCT_DIR", local_dir)
    monkeypatch.setattr(CNFutures, "term_contract_has_day_data", lambda _: False)
    monkeypatch.setattr(DataProviderProductTS, "available_for_product", lambda _: [
        SimpleNamespace(key="third-party", get_path=lambda _: other_file),
    ])
    assert price_services.contract_data_path_for(uid, SimpleNamespace()) == str(other_file)
    assert find_catalog_contract(uid) is None

    local_file = local_dir / "CFFEX_F_T_2403.parquet"
    local_file.touch()
    assert catalog_minute_contract_path(uid) == local_file
    assert find_catalog_contract(uid).name == uid
    with pytest.raises(ValueError, match="unsupported LocalCNFutures contract UID"):
        catalog_minute_contract_path("CFFEX|F|T|../../outside")
