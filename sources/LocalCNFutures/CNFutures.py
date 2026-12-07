from typing import Any, Dict, List, Optional, Tuple, cast
import pandas as pd
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock
from tools.products.Futures import Futures, FuturesContract
from tools.data.types import DataColumn
from tools.data.types import DataFreq
from tools.data.views.ProductDataView import ProductDataView
from tools.products.AdjustableTermStructure import TERM_CONTRACT_UID_COL, TERM_TRADING_DAY_COL
from sources.LocalCNFutures import SOURCE_DATA_DIR, TERM_STRUCTURE_PATH
from sources.LocalCNFutures.adjustment_rolls import (
    adjustment_roll_revision, read_adjustment_rolls,
)
from sources.LocalCNFutures.clearing_rules import register_local_cnfutures_exchange_rules
from sources.LocalCNFutures.product_catalog import load_product_catalog
from sources.LocalCNFutures.trading_sessions import infer_trading_day_close_time
from sources.LocalCNFutures.nautilus_adapter import CONTRACT_DAY1, CONTRACT_MIN1, SIGNAL_MIN1
from sources.LocalCNFutures.contract_files import (
    contract_alias_from_path,
    contract_uid_from_exchange_contract,
    resolve_contract_parquet_path,
)

_data = load_product_catalog(sync=False)


def _trading_day(value: Any) -> pd.Timestamp:
    """Coerce one request bound to a naive, normalized trading day.

    The engine hands a source its own time value (``tools.data.types.DataTime``,
    which carries a pandas timestamp in ``.ts``).  Accepting that, a plain
    timestamp and a date string keeps a data bound independent of which layer
    produced it, instead of failing deep inside the pandas constructor.
    """
    moment = getattr(value, "ts", value)
    day = pd.Timestamp(moment).normalize()
    return day.tz_localize(None) if day.tz is not None else day


data_dir_min = os.path.join(SOURCE_DATA_DIR, 'main_mink')
data_path_day = os.path.join(SOURCE_DATA_DIR, 'main_series_adjusted.parquet')
data_dir_day = os.path.join(SOURCE_DATA_DIR, 'main_dayk')
data_type = 'parquet'


@lru_cache(maxsize=8)
def _series_parquet_stems(
    directory: str, directory_mtime_ns: int, directory_size: int,
) -> frozenset[str]:
    """Index one series directory once per directory revision.

    Product tree construction may enumerate thousands of products. Replacing
    one ``isfile`` call per product with a cached filename set keeps that work
    proportional to the directory listing, without opening or scanning bars.
    """
    del directory_mtime_ns, directory_size
    try:
        with os.scandir(directory) as entries:
            return frozenset(
                entry.name[:-len('.' + data_type)]
                for entry in entries
                if entry.name.endswith('.' + data_type)
            )
    except OSError:
        return frozenset()


def _has_series_parquet(directory: str, alias: str) -> bool:
    try:
        stat = os.stat(directory)
    except OSError:
        return False
    stem = str(alias).replace('|', '_')
    return stem in _series_parquet_stems(
        directory, stat.st_mtime_ns, stat.st_size,
    )

file_list_min = [
    os.path.join(data_dir_min, f)
    for f in os.listdir(data_dir_min)
    if f.endswith('.' + data_type) and '_S' not in f and '-S' not in f
]
file_list_day = [
    os.path.join(data_dir_day, f)
    for f in os.listdir(data_dir_day)
    if f.endswith('.' + data_type) and '_S' not in f and '-S' not in f
]
DataColumnMapping = {
    DataColumn.OPEN: 'open_price',
    DataColumn.HIGH: 'highest_price',
    DataColumn.LOW: 'lowest_price',
    DataColumn.CLOSE: 'close_price',
    DataColumn.VOLUME: 'volume',
    DataColumn.TURNOVER: 'turnover',
    DataColumn.OPEN_INTEREST: 'open_interest',
    DataColumn.TIME_COL_DAY: 'trading_day',
    DataColumn.TIME_COL_MIN: 'trade_time',
    DataColumn.TIMESTAMP: 'trade_timestamp',
    DataColumn.TWAP: 'twap',
    DataColumn.VWAP: 'vwap',
    DataColumn.SETTLEMENT_PRICE: 'settlement_price',
    DataColumn.ADJUSTMENT_MUL: 'adjustment_mul',
    DataColumn.ADJUSTMENT_ADD: 'adjustment_add',
    DataColumn.UPPER_LIMIT_PRICE: 'upper_limit_price',
    DataColumn.LOWER_LIMIT_PRICE: 'lower_limit_price',
    DataColumn.PRE_SETTLEMENT_PRICE: 'pre_settlement_price',
    DataColumn.OPEN_ADJUSTED: 'open_price_adjusted',
    DataColumn.HIGH_ADJUSTED: 'highest_price_adjusted',
    DataColumn.LOW_ADJUSTED: 'lowest_price_adjusted',
    DataColumn.CLOSE_ADJUSTED: 'close_price_adjusted',
    DataColumn.ADJUST_SUFFIX: '_adjusted',
    DataColumn.PRODUCT_NAME: 'unique_instrument_id',
}

exchange_map = {
    "DCE": "DCE",
    "CZCE": "CZC",
    "INE": "INE",
    "SHFE": "SHF",
    "CFFEX": "CFE",
    "GFEX": "GFE"
}

exchange_map_reversed = {v: k for k, v in exchange_map.items()}
register_local_cnfutures_exchange_rules()
datacolumn_map_reversed = {v: k for k, v in DataColumnMapping.items()}

code_col_name = '品种代码'
variety_col_name = '合约标的'
category_col_name = '类别'
exchange_col_name = '交易所'
exchange_code_col_name = '交易所代码'
night_time_col_name = '夜盘时间'
day_time_col_name = '日盘时间'
version_col_name = '版本'
highest_version_col_name = '最高版本'
enddate_col_name = '标准合约终止交易日'

name_code_version_dict = {}
contract_mapping_path = os.path.join(SOURCE_DATA_DIR, 'wind_mapping.parquet')
_CNFUTURES_BY_NAME: Dict[str, "CNFutures"] = {}
_CNFUTURES_CONTRACT_TO_PRODUCT_BY_PATH: Dict[str, Dict[str, str]] = {}
_CNFUTURES_PRODUCT_TO_CONTRACTS_BY_PATH: Dict[str, Dict[str, List[str]]] = {}


def _infer_unique_version(code: str, exchange_short: Optional[str] = None) -> Optional[str]:
    """Infer version when a product has exactly one version in metadata."""
    df = _data[_data[code_col_name].astype(str) == str(code)]
    if exchange_short is not None:
        exch = exchange_map_reversed.get(exchange_short, exchange_short)
        df = df[df[exchange_code_col_name].astype(str) == str(exch)]
    versions = sorted(set(pd.Series(df[version_col_name]).dropna().astype(str)))
    return versions[0] if len(versions) == 1 else None

def get_by_code_and_version(code: str, version: Optional[str], name: str) -> str | None:
    if version is None:
        return None
    if name not in name_code_version_dict:
        name_code_version_dict[name] = {
            (str(row[code_col_name]), str(row[version_col_name])): (
                None if pd.isna(row[name]) else str(row[name])
            )
            for _, row in _data.iterrows()
        }
    return name_code_version_dict[name].get((code, version))


def _text_or_default(value: Any, default: str) -> str:
    return default if value is None or pd.isna(value) or not str(value).strip() else str(value)


def _patch_czc_contract_decade(row: pd.Series) -> Optional[str]:
    contract = row.get('CONTRACT')
    if not isinstance(contract, str):
        return None
    if not contract.endswith('CZC'):
        return contract
    enddate = row.get('ENDDATE')
    if pd.isna(enddate):
        return None
    digits = ''.join(filter(str.isdigit, contract))
    if len(digits) == 4:
        return contract
    if len(digits) != 3:
        return None

    end_str = pd.Timestamp(enddate).strftime('%Y%m%d')
    next_two = str(int(end_str[2:4]) + 1).zfill(2)
    decade = end_str[2] if digits[0] == end_str[3] else (next_two[0] if digits[0] == next_two[-1] else None)
    return contract.replace(digits, decade + digits) if decade else None


def _contract_to_uid(contract: Optional[str]) -> Optional[str]:
    if not isinstance(contract, str) or '.' not in contract:
        return None
    try:
        return contract_uid_from_exchange_contract(contract)
    except ValueError:
        return None


def _cn_futures_contract_maps(path: Optional[str] = None) -> tuple[Dict[str, str], Dict[str, List[str]]]:
    path = path or contract_mapping_path
    if path not in _CNFUTURES_CONTRACT_TO_PRODUCT_BY_PATH:
        mapping = (
            pd.read_parquet(path)
            .rename(columns={'S_INFO_WINDCODE': 'PRODUCT', 'FS_MAPPING_WINDCODE': 'CONTRACT'})
        )
        mapping = mapping.dropna(subset=['PRODUCT', 'CONTRACT'])
        mapping['CONTRACT_PATCHED'] = mapping.apply(_patch_czc_contract_decade, axis=1)
        mapping['CONTRACT_UID'] = mapping['CONTRACT_PATCHED'].apply(_contract_to_uid)
        mapping = mapping.dropna(subset=['CONTRACT_UID'])
        mapping = mapping[['PRODUCT', 'CONTRACT_UID']].drop_duplicates()

        contract_to_product = {
            str(row.CONTRACT_UID): str(row.PRODUCT)
            for row in mapping.itertuples(index=False)
        }
        product_to_contracts: Dict[str, List[str]] = {}
        for contract_uid, product_name in contract_to_product.items():
            product_to_contracts.setdefault(product_name, []).append(contract_uid)

        _CNFUTURES_CONTRACT_TO_PRODUCT_BY_PATH[path] = contract_to_product
        _CNFUTURES_PRODUCT_TO_CONTRACTS_BY_PATH[path] = product_to_contracts
    return (
        _CNFUTURES_CONTRACT_TO_PRODUCT_BY_PATH[path],
        _CNFUTURES_PRODUCT_TO_CONTRACTS_BY_PATH[path],
    )

class CNFuturesContract(FuturesContract):
    """中国期货单个合约（固定计价货币 CNY，时区 Asia/Shanghai）。"""
    def get_instrument_fields(self) -> dict[str, Any]:
        from .instrument_fields import instrument_fields
        return instrument_fields(self)

    def __init__(self, name: str, point_value: Optional[int] = None):
        super().__init__(name, point_value, 'CNY', timezone='Asia/Shanghai')
        self.DAY1 = _CNFuturesContractTermStructureView(
            alias="DAY1", object=self, data_freq=DataFreq.DAY1, timezone=self.timezone
        )

    def get_parent_product(self, term_structure_paths: Optional[list[str]] = None):
        if getattr(self, '_parent_product_loaded', False):
            return getattr(self, '_parent_product_cache', None)
        parent = CNFutures.get_contract_parent(self.name)
        if parent is None:
            parent = super().get_parent_product(term_structure_paths=term_structure_paths)
        setattr(self, '_parent_product_cache', parent)
        setattr(self, '_parent_product_loaded', True)
        return parent

@lru_cache(maxsize=4)
def _term_contract_uids(path: str, mtime_ns: int, size: int) -> frozenset[str]:
    """Source-owned availability index; read no OHLC rows for a catalog listing."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    values = pq.read_table(path, columns=[TERM_CONTRACT_UID_COL]).column(TERM_CONTRACT_UID_COL)
    return frozenset(str(value) for value in pc.unique(values).to_pylist()
                     if value is not None)


def term_contract_has_day_data(uid: str, path: str = TERM_STRUCTURE_PATH) -> bool:
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return False
    return str(uid) in _term_contract_uids(path, stat.st_mtime_ns, stat.st_size)


class _CNFuturesContractTermStructureView(ProductDataView):
    """DAY1 view for a listed contract backed by the normalized term-structure artifact."""

    def get_and_adjust_cols(
        self,
        cols: List[str] | str,
        copy: bool = True,
        start_dt: Optional[Any] = None,
        end_dt: Optional[Any] = None,
        warmup_window: Optional[Any] = None,
        source: Optional[Any] = None,
    ) -> pd.DataFrame:
        if not isinstance(cols, list):
            cols = [cols]
        parent = self.object.get_parent_product()
        path = parent.get_term_structure_path() if parent is not None else None
        if not path:
            raise ValueError(f"No term structure path available for contract {self.object.name}")
        df = pd.read_parquet(
            path,
            filters=[(TERM_CONTRACT_UID_COL, "==", self.object.name)],
        )
        if df.empty:
            return pd.DataFrame(columns=cols)
        days = pd.to_datetime(df[TERM_TRADING_DAY_COL]).dt.normalize()
        if start_dt is not None:
            start_day = _trading_day(start_dt)
            df = df.loc[days >= start_day]
            days = days.loc[df.index]
        if end_dt is not None:
            end_day = _trading_day(end_dt)
            df = df.loc[days <= end_day]
            days = days.loc[df.index]
        result = df[[column for column in cols if column in df.columns]].copy() if copy else df[
            [column for column in cols if column in df.columns]
        ]
        result.index = pd.DatetimeIndex(days, name=DataFreq.DAY1.name)
        return result.sort_index()

class CNFutures(Futures):
    """中国期货主力品种，附带行业分类、细分行业分类、日夜盘时段分类及中文品种名称。"""

    _is_cn_futures_main_product = True

    def get_instrument_fields(self) -> dict[str, Any]:
        from .instrument_fields import instrument_fields
        return instrument_fields(self)

    def __init__(self, name: str, point_value: Optional[int] = None, 
                 roller_info_path: Optional[str] = None,
                 data_path: Optional[str] = None,
                 term_structure_path: Optional[str] = None):
        super().__init__(
            name,
            point_value,
            'CNY',
            roller_info_path,
            term_structure_path,
            CNFuturesContract,
            timezone='Asia/Shanghai',
        )
        self.alias = name.split('@')[0]
        self.code = self.alias.split('.')[0]
        exchange_short = self.alias.split('.')[1] if '.' in self.alias else None
        self.exchange_id = exchange_map_reversed.get(exchange_short, exchange_short)
        self.version = name.split('@')[1] if '@' in name else _infer_unique_version(self.code, exchange_short)
        self.desc = get_by_code_and_version(self.code, self.version, variety_col_name) or self.alias
        _CNFUTURES_BY_NAME[self.name] = self
        _CNFUTURES_BY_NAME[self.alias] = self

    @classmethod
    def get_by_product_name(cls, product_name: str) -> Optional["CNFutures"]:
        return _CNFUTURES_BY_NAME.get(str(product_name))

    # ------------------------------------------------------------------
    # 品种中文名 → 品种代码 反向映射
    # ------------------------------------------------------------------
    _DESC_TO_CODE: Dict[str, str] | None = None  # lazy loaded

    @classmethod
    def desc_to_code(cls, desc: str, extra_map: Dict[str, str] | None = None) -> str:
        """根据合约标的（中文名）返回品种代码。

        数据源：SQLite 规范品种视图中的「合约标的」→「品种代码」。
        首次调用会构建缓存映射。
        可传入 extra_map 补充 SQLite catalog 覆盖不到的别名（如国信页面用名）。
        未找到时返回原字符串。
        """
        if cls._DESC_TO_CODE is None:
            cls._DESC_TO_CODE = {}
            for _, row in _data.iterrows():
                variety = _text_or_default(row[variety_col_name], "").strip()
                code = _text_or_default(row[code_col_name], "").strip()
                if variety and code:
                    cls._DESC_TO_CODE[variety] = code
        desc_str = str(desc)
        # priority: extra_map > SQLite catalog
        if extra_map and desc_str in extra_map:
            return extra_map[desc_str]
        return cls._DESC_TO_CODE.get(desc_str, desc)

    # ------------------------------------------------------------------
    # 交易所 → 品种中文名列表（用于反向排除等场景）
    # ------------------------------------------------------------------
    _PRODUCTS_BY_EXCHANGE: Dict[str, List[str]] | None = None

    @classmethod
    def products_by_exchange(cls) -> Dict[str, List[str]]:
        """返回 {交易所代码: [合约标的...]} 的映射。"""
        if cls._PRODUCTS_BY_EXCHANGE is None:
            result: Dict[str, List[str]] = {}
            for _, row in _data.iterrows():
                exch_raw = _text_or_default(row.get(exchange_code_col_name), "").strip()
                variety = _text_or_default(row.get(variety_col_name), "").strip()
                if not exch_raw or not variety:
                    continue
                exch_map = {
                    "SHF": "SHFE", "CZC": "CZCE", "CFE": "CFFEX",
                    "GFE": "GFEX", "DCE": "DCE", "INE": "INE",
                }
                exch_code = exch_map.get(exch_raw, exch_raw)
                result.setdefault(exch_code, [])
                if variety not in result[exch_code]:
                    result[exch_code].append(variety)
            cls._PRODUCTS_BY_EXCHANGE = result
        return cls._PRODUCTS_BY_EXCHANGE

    @classmethod
    def get_contract_parent(cls, contract_uid: str, mapping_path: Optional[str] = None) -> Optional["CNFutures"]:
        contract_to_product, _ = _cn_futures_contract_maps(mapping_path)
        product_name = contract_to_product.get(str(contract_uid))
        return cls.get_by_product_name(product_name) if product_name else None

    @classmethod
    def get_contracts_for_product(cls, product_name: str, mapping_path: Optional[str] = None) -> List[str]:
        _, product_to_contracts = _cn_futures_contract_maps(mapping_path)
        return list(product_to_contracts.get(str(product_name), []))

    def get_roller_info_path(self) -> str:
        if not hasattr(self, '_ROLLER_INFO_PATH_CACHED'):
            from sources.LocalCNFutures import ROLLER_INFO_PATH
            self._ROLLER_INFO_PATH_CACHED = ROLLER_INFO_PATH
        return self._ROLLER_INFO_PATH_CACHED

    def get_term_structure_path(self, curve_variant: str = "listed_contracts") -> str:
        if curve_variant != "listed_contracts":
            raise KeyError(f"Unsupported LocalCNFutures curve variant: {curve_variant}")
        if self.term_structure_path:
            return self.term_structure_path
        if not hasattr(self, '_TERM_STRUCTURE_PATH_CACHED'):
            from sources.LocalCNFutures import TERM_STRUCTURE_PATH
            self._TERM_STRUCTURE_PATH_CACHED = TERM_STRUCTURE_PATH
        return self._TERM_STRUCTURE_PATH_CACHED

    def get_series_variants(self):
        from tools.products.series import ProductSeriesRef

        has_primary_minute_data = _has_series_parquet(data_dir_min, self.alias)
        variants = [
            ProductSeriesRef(
                self, item.variant, {
                    "primary_raw": "主连 · 原始",
                    "primary_adjusted": "主连 · 前复权",
                }.get(item.variant, item.label), item.backing_product_name,
                adjusted=item.adjusted,
                selectable_product=has_primary_minute_data,
                source_member_id=(
                    "LocalCNFuturesMIN1" if has_primary_minute_data else ""
                ),
            )
            for item in super().get_series_variants()
        ]
        if self.supports_adjusted_price() and has_primary_minute_data:
            variants.append(ProductSeriesRef(
                self, "primary_causal_back_adjusted", "主连 · 因果后复权",
                self.name, adjusted=True, selectable_product=True,
                source_member_id="LocalCNFuturesMIN1",
            ))
        secondary_name = self.alias.replace(".", "_S.", 1)
        has_secondary = _has_series_parquet(data_dir_min, secondary_name)
        if has_secondary:
            variants.extend([
                ProductSeriesRef(
                    self, "secondary_raw", "次主连 · 原始", secondary_name,
                    selectable_product=True, source_member_id="LocalCNFuturesMIN1",
                ),
                ProductSeriesRef(
                    self, "secondary_adjusted", "次主连 · 前复权",
                    secondary_name, adjusted=True, selectable_product=True,
                    source_member_id="LocalCNFuturesMIN1",
                ),
            ])
            if self.supports_adjusted_price():
                variants.append(ProductSeriesRef(
                    self, "secondary_causal_back_adjusted", "次主连 · 因果后复权",
                    secondary_name, adjusted=True, selectable_product=True,
                    source_member_id="LocalCNFuturesMIN1",
                ))
        return variants

    @staticmethod
    def _adjustment_number(value: Any) -> float | None:
        if value is None or pd.isna(value):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def contract_listing_metadata(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Expose LocalCNFutures naming and roll-adjustment semantics."""
        forward_mul = self._adjustment_number(row.get('FORWARD_FACTOR'))
        backward_mul = self._adjustment_number(row.get('BACKWARD_FACTOR'))
        return {
            'naming_scheme': 'local_cnfutures_contract_uid_v1',
            'forward_adjustment_mul': forward_mul,
            'forward_adjustment_add': self._adjustment_number(
                row.get('FORWARD_ADD')
            ) if row.get('FORWARD_ADD') is not None else (
                0.0 if forward_mul is not None else None
            ),
            'backward_adjustment_mul': backward_mul,
            'backward_adjustment_add': self._adjustment_number(
                row.get('BACKWARD_ADD')
            ) if row.get('BACKWARD_ADD') is not None else (
                0.0 if backward_mul is not None else None
            ),
            'adjustment_ratio': self._adjustment_number(row.get('ADJ_RATIO')),
        }

from tools.products.Product import Product


def _contract_data_path(folder: str, alias: str) -> str:
    """Resolve both Windows-safe and legacy contract parquet filenames."""
    return str(resolve_contract_parquet_path(folder, alias))


def _resolve_contract_reference(reference: str) -> str | None:
    """Normalize exchange and storage spellings to the LocalCNFutures UID."""
    text = str(reference or '').strip().upper()
    if not text:
        return None
    if text.count('|') >= 3:
        return text
    try:
        return contract_uid_from_exchange_contract(text)
    except ValueError:
        return None


def _resolve_product_reference(reference: str) -> str | None:
    """Resolve source aliases to the canonical LocalCNFutures product name."""
    text = str(reference or '').strip().upper()
    product = CNFutures.get_by_product_name(text)
    return str(getattr(product, 'name', '') or '') or None


def _asset_class_for_local_future(product: Product) -> str | None:
    """Classify only known China futures contracts/products, never by price."""
    name = str(getattr(product, 'name', '') or '').upper()
    if '|F|' in name:
        parts = name.split('|')
        if len(parts) < 4:
            return None
        exchange, code = parts[0], parts[2]
    elif '.' in name:
        code, suffix = name.split('.', 1)
        short_exchange = suffix.split('@')[0]
        exchange = exchange_map_reversed.get(short_exchange, short_exchange)
    else:
        return None
    if exchange == 'CFFEX':
        if code in {'T', 'TF', 'TS', 'TL'}:
            return 'DEBT'
        if code in {'IF', 'IH', 'IC', 'IM'}:
            return 'EQUITY'
        return None
    if exchange in {'DCE', 'CZCE', 'INE', 'SHFE', 'GFEX'}:
        return 'COMMODITY'
    return None


_RULE_PROVIDER_CACHE: tuple[object, tuple[object, ...], object] | None = None
_RULE_PROVIDER_LOCK = Lock()


def _rule_revision_for(connection, path: Path) -> tuple[object, ...]:
    row = connection.execute(
        "SELECT revision FROM historical_field_revision WHERE id = 1"
    ).fetchone()
    if row is None:
        raise ValueError("rule store has no revision row")
    return path.as_posix(), int(row[0])


def _rule_store_revision() -> tuple[object, ...] | None:
    """Return the current path/WAL/row revision without opening a caller transaction."""
    try:
        from tools.data.hub import DataHub
        hub = DataHub.get_instance()
        path = hub.get_store_path('openctp').resolve()
        with hub.connect_store('openctp') as conn:
            return _rule_revision_for(conn, path)
    except Exception:
        return None


def _clear_rule_provider_cache() -> None:
    global _RULE_PROVIDER_CACHE
    with _RULE_PROVIDER_LOCK:
        _RULE_PROVIDER_CACHE = None


def _strict_exchange_field_history():
    """Load strict rules once per committed store revision, in one snapshot."""
    global _RULE_PROVIDER_CACHE
    from tools.data.field_history import (
        ensure_historical_field_schema, load_historical_field_frame,
        load_market_rule_field_provider,
    )
    from tools.data.hub import DataHub

    loader = load_market_rule_field_provider
    try:
        hub = DataHub.get_instance()
        path = hub.get_store_path('openctp').resolve()
    except Exception:
        return loader(include_openctp_latest=False, transaction_fee_source='exchange')
    with _RULE_PROVIDER_LOCK:
        with hub.connect_store('openctp') as conn:
            ensure_historical_field_schema(conn)
            conn.execute("SAVEPOINT rule_provider_snapshot")
            try:
                revision = _rule_revision_for(conn, path)
                cached = _RULE_PROVIDER_CACHE
                if cached is not None and cached[0] is loader and cached[1] == revision:
                    return cached[2]
                frame = load_historical_field_frame(connection=conn, ensure_schema=False)
                provider = loader(
                    frame=frame, include_openctp_latest=False,
                    transaction_fee_source='exchange',
                )
                _RULE_PROVIDER_CACHE = (loader, revision, provider)
                return provider
            finally:
                conn.execute("ROLLBACK TO rule_provider_snapshot")
                conn.execute("RELEASE rule_provider_snapshot")


def _declare_source_semantics(
    source, *, instrument_scope: str, bar_time_semantics: str,
    raw_timestamp_unit: str,
):
    """Attach source-owned meanings while retaining all physical column maps."""
    source.instrument_scope = instrument_scope
    source.asset_class_resolver = _asset_class_for_local_future
    source.bar_time_semantics = bar_time_semantics
    source.raw_timestamp_unit = raw_timestamp_unit
    source.trading_field_provider_ref = 'FieldHistory:market_rules:exchange'
    source.trading_field_related_members = ('FieldHistory:market_rules:exchange',)
    source.trading_field_latest_provider = 'OpenCTP:latest'
    source.trading_field_latest_source_prefix = 'openctp/latest_snapshot'
    source.trading_field_effective_clock = 'effective_timestamp_or_trading_day'
    source.trading_field_provider_loader = _strict_exchange_field_history
    return source


def register_source_declarations() -> None:
    """Register contract feed definitions without enumerating contract files."""
    data_dir_min = os.path.join(SOURCE_DATA_DIR, 'data_mink_product')

    from tools.data.types import DataFreq
    from tools.data.providers import DataProviderProductTS
    _declare_source_semantics(DataProviderProductTS(
        key = 'LocalCNFuturesContractMIN1',
        data_freq = DataFreq.MIN1,
        if_object_is_in_source=lambda object: os.path.isfile(
            _contract_data_path(data_dir_min, object.alias)
        ),
        get_object_path=lambda object: _contract_data_path(data_dir_min, object.alias),
        naming_scheme='local_cnfutures_contract_uid_v1',
        reference_resolver=_resolve_contract_reference,
        timezone = 'Asia/Shanghai',
        time_cols_mapping={'trade_time': '1min', 'trading_day': '1day'},
        data_cols_mapping=datacolumn_map_reversed,
        nautilus_adapter=CONTRACT_MIN1,
    ), instrument_scope='physical_contract', bar_time_semantics='interval_end',
        raw_timestamp_unit='ms')

    _declare_source_semantics(DataProviderProductTS(
        key='LocalCNFuturesContractDAY1',
        data_freq=DataFreq.DAY1,
        if_object_is_in_source=lambda obj: isinstance(obj, CNFuturesContract)
        and term_contract_has_day_data(obj.name),
        get_object_path=lambda obj: TERM_STRUCTURE_PATH,
        naming_scheme='local_cnfutures_contract_uid_v1',
        reference_resolver=_resolve_contract_reference,
        contract_data_layout='term_structure_snapshot',
        timezone='Asia/Shanghai',
        time_cols_mapping={'TRADING_DAY': '1day'},
        data_cols_mapping={
            'OPEN': DataColumn.OPEN, 'HIGH': DataColumn.HIGH,
            'LOW': DataColumn.LOW, 'CLOSE': DataColumn.CLOSE,
            'VOLUME': DataColumn.VOLUME,
            'OPEN_INTEREST': DataColumn.OPEN_INTEREST,
            'SETTLEMENT_PRICE': DataColumn.SETTLEMENT_PRICE,
            'PRE_SETTLEMENT_PRICE': DataColumn.PRE_SETTLEMENT_PRICE,
        },
        nautilus_adapter=CONTRACT_DAY1,
    ), instrument_scope='physical_contract', bar_time_semantics='trading_day_label',
        raw_timestamp_unit='date_label')


def get_all_futures_contract() -> List[Product]:
    """返回合约粒度的所有 CNFuturesContract 列表（基于合约分钟数据目录）。"""

    register_source_declarations()
    data_dir_min = os.path.join(SOURCE_DATA_DIR, 'data_mink_product')

    contract_list = []
    for file_path in os.listdir(data_dir_min):
        if file_path.endswith('.' + data_type):
            raw_name = contract_alias_from_path(file_path)
            contract = CNFuturesContract(name=raw_name)
            contract_list.append(contract)
    return contract_list

def get_object_path(object: Product, folder: str):
    safe_alias = object.alias.replace('|', '_')
    path = os.path.join(folder, f"{safe_alias}.{data_type}")
    
    # Module reload creates a new CNFutures class while live testers may still
    # hold products from the previous class. Use a stable capability marker.
    if not getattr(object, '_is_cn_futures_main_product', False) or not os.path.isfile(path):
        return ''
    else:
        import pyarrow.parquet as pq
        parquet_file = pq.ParquetFile(path)
        target_col = 'trade_time'

        # 1. 获取所有列名，找到目标列的索引
        schema = parquet_file.schema_arrow
        col_names = schema.names
        if target_col not in col_names:
            return path
        col_idx = col_names.index(target_col)

        # 2. 遍历所有 Row Group，取出该列统计信息中的最小值
        min_value = None
        for i in range(parquet_file.num_row_groups):
            rg_meta = parquet_file.metadata.row_group(i)
            col_meta = rg_meta.column(col_idx)
            stats = col_meta.statistics
            
            if stats is not None and stats.min is not None:
                current_min = stats.min
                if min_value is None or current_min < min_value:
                    min_value = current_min

        if min_value is None:
            # 如果统计信息缺失，退化为读取整列数据（较慢）
            table = pq.read_table(path, columns=[target_col])
            min_value = table[target_col].min().as_py()

        enddate = get_by_code_and_version(object.code, object.version, enddate_col_name)
        if enddate is not None and pd.Timestamp(min_value) > pd.Timestamp(enddate):
            return ''
        return path


def _product_names_from_catalog(catalog: pd.DataFrame) -> List[str]:
    keyed = catalog.copy()
    keyed['_KEY'] = (
        keyed[code_col_name].astype(str)
        + '|'
        + keyed[exchange_code_col_name].astype(str)
    )
    version_count = keyed.groupby('_KEY')[version_col_name].nunique(dropna=True).to_dict()

    names = []
    for _, row in keyed.iterrows():
        base_name = str(row['_product_name'])
        version = row[version_col_name]
        key = str(row['_KEY'])
        if pd.isna(version) or version_count.get(key, 0) <= 1:
            names.append(base_name)
        else:
            names.append(f"{base_name}@{version}")
    return names


def get_all_futures() -> List[CNFutures]:
    """注册 MIN1/DAY1 数据源并返回全量 CNFutures 主力品种列表。"""

    from tools.data.types import DataFreq
    from tools.data.providers import DataProviderProductTS
    _declare_source_semantics(DataProviderProductTS(
        key = 'LocalCNFuturesMIN1',
        data_freq = DataFreq.MIN1,
        get_object_path=lambda object: get_object_path(object, data_dir_min),
        naming_scheme='local_cnfutures_product_alias_v1',
        reference_resolver=_resolve_product_reference,
        read_adjustment_rolls=read_adjustment_rolls,
        adjustment_roll_revision=adjustment_roll_revision,
        timezone = 'Asia/Shanghai',
        time_cols_mapping={'trade_time': '1min', 'trading_day': '1day'},
        data_cols_mapping=datacolumn_map_reversed,
        nautilus_adapter=SIGNAL_MIN1,
    ), instrument_scope='continuous_signal', bar_time_semantics='interval_end',
        raw_timestamp_unit='ms')
    _declare_source_semantics(DataProviderProductTS(
        key = 'LocalCNFuturesDAY1',
        data_freq = DataFreq.DAY1,
        get_object_path=lambda object: get_object_path(object, data_dir_day),
        naming_scheme='local_cnfutures_product_alias_v1',
        reference_resolver=_resolve_product_reference,
        read_adjustment_rolls=read_adjustment_rolls,
        adjustment_roll_revision=adjustment_roll_revision,
        timezone = 'Asia/Shanghai',
        time_cols_mapping={'trading_day': '1day'},
        data_cols_mapping=datacolumn_map_reversed,
    ), instrument_scope='continuous_signal', bar_time_semantics='trading_day_label',
        raw_timestamp_unit='date_label')

    return [CNFutures(name) for name in _product_names_from_catalog(_data)]

CNFUTURES = get_all_futures()
CNFUTURES_CATEGORY_SECTOR = {}
CNFUTURES_CATEGORY_DAYNIGHT = {}
for product in CNFUTURES:
    CNFUTURES_CATEGORY_SECTOR[product] = _text_or_default(
        get_by_code_and_version(product.code, product.version, category_col_name),
        "未分类",
    )
    day_time = get_by_code_and_version(product.code, product.version, day_time_col_name)
    night_time = get_by_code_and_version(product.code, product.version, night_time_col_name)
    if product.version is None:
        catalog_rows = _data[_data['_product_name'].astype(str) == product.alias]
        catalog_row = catalog_rows.iloc[0] if not catalog_rows.empty else None
        if catalog_row is not None:
            day_time = catalog_row.get(day_time_col_name)
            night_time = catalog_row.get(night_time_col_name)
    day_text = _text_or_default(day_time, "")
    night_text = _text_or_default(night_time, "")
    product.trading_day_sessions = day_text
    product.night_session = night_text
    product.trading_day_close_time = infer_trading_day_close_time(day_text, night_text)
    if not day_text and not night_text:
        CNFUTURES_CATEGORY_DAYNIGHT[product] = "未知"
    elif night_text:
        CNFUTURES_CATEGORY_DAYNIGHT[product] = f"{day_text},{night_text}"
    else:
        CNFUTURES_CATEGORY_DAYNIGHT[product] = day_text

from tools.products.categories.Category import Category

_MEANINGFUL_SECTOR_VALUES = sorted({
    value
    for value in CNFUTURES_CATEGORY_SECTOR.values()
    if str(value).strip() and str(value).strip() not in {"未分类", "Others"}
})
if not _MEANINGFUL_SECTOR_VALUES:
    # A node may have product files but no optional sector-reference table
    # yet.  Keep the data source usable and let callers distinguish the
    # fallback through the ordinary category label instead of failing while
    # constructing a finite parameter with an empty value space.
    _MEANINGFUL_SECTOR_VALUES = ["未分类"]

CNFuturesSectorCategory = Category(
    alias = '行业',
    type = CNFutures,
    categories = _MEANINGFUL_SECTOR_VALUES,
)
CNFuturesSectorCategory._whether_is_in_category = lambda catname, obj: catname == CNFUTURES_CATEGORY_SECTOR.get(obj)
CNFuturesSectorCategory.objs = CNFUTURES

CNFuturesDayNightTimeCategory = Category(
    alias = '日夜盘',
    type = CNFutures,
    # A fresh node can have no futures installed (for example, a fund-only
    # research node). Keep the optional category valid without inventing a
    # Product or an observed trading session; its object set remains empty.
    categories = sorted(set(CNFUTURES_CATEGORY_DAYNIGHT.values())) or ["未知"],
)
CNFuturesDayNightTimeCategory._whether_is_in_category = lambda catname, obj: catname == CNFUTURES_CATEGORY_DAYNIGHT.get(obj)
CNFuturesDayNightTimeCategory.objs = CNFUTURES

def get_value_alias_for_day_night_time_category(x: str) -> str:
    """先按夜盘存在性分流，再细分日盘或夜盘时间段。"""
    if '23:00' in x:
        return '夜盘1'
    if '01:00' in x:
        return '夜盘2'
    if '02:30' in x:
        return '夜盘3'
    if '21:00' in x:
        return x
    if '15:15' in x:
        return '日盘2'
    if '09:30' in x:
        return '日盘3'
    return '日盘'
CNFuturesDayNightTimeCategory.get_value_alias = get_value_alias_for_day_night_time_category

CNFuturesSectorNightTimeCategory = (
    CNFuturesSectorCategory * CNFuturesDayNightTimeCategory
    if _MEANINGFUL_SECTOR_VALUES
    else CNFuturesDayNightTimeCategory
)
