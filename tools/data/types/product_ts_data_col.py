# =============================================================================
# tools/data/product_ts_data_col.py
# 数据列枚举模块
#
# 定义全项目支持的数据列。使用自定义元类 (DataColumnMeta) 支持多种写法直接访问枚举成员：
#   DataColumn('OPEN') / DataColumn('O') / DataColumn('DataColumn.OPEN') / DataColumn['OPEN']
# =============================================================================
from dataclasses import dataclass
from enum import EnumMeta, Enum
from collections.abc import Mapping
from typing import Any

import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).parent.parent.parent))

class DataColumnMeta(EnumMeta):
    """
    DataColumn 的元类。

    扩展了标准 EnumMeta，使得可配了三种方式构造枚举成员：
      1. 通过存储的简短代号，如 'O'
      2. 通过枚举成员名，如 'OPEN'
      3. 通过带前缀的名称，如 'DataColumn.OPEN'
    同样支持 cls['OPEN'] 下标语法。
    """
    def __call__(cls, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        """DataColumn('OPEN') / DataColumn('O') / DataColumn('DataColumn.OPEN') 均可正确解析。"""
        if not args:
            return super().__call__(*args, **kwargs)
        value = args[0]
        # 如果已经是枚举实例，直接返回
        if isinstance(value, cls):
            return value
        try:
            # 尝试通过存储值（如 'O'）或去掉前缀后的名称（如 'OPEN'）
            return super().__call__(value.removeprefix('DataColumn.'))
        except ValueError:
            pass
        try:
            # 尝试通过键名访问（查找枚举成员名）
            return super().__getitem__(value.removeprefix('DataColumn.'))
        except KeyError:
            raise ValueError(f"Invalid data column: {value}")
        
    def __getitem__(cls, key):
        """DataColumn['OPEN'] 下标语法支持。"""
        return cls.__call__(key)
        
class DataColumn(Enum, metaclass=DataColumnMeta):
    """
    数据列枚举。

    每个成员对应一个数据列类型，存储值为简短字符串代号，
    实际数据文件中的列名则由 DataSource.data_cols_mapping 提供映射。
    """    
    OPEN = 'O'                  # 开盘价
    HIGH = 'H'                  # 最高价
    LOW = 'L'                   # 最低价
    CLOSE = 'C'                 # 收盘价
    VOLUME = 'V'                # 成交量
    TURNOVER = 'TO'             # 成交额
    OPEN_INTEREST = 'OI'        # 持仓量
    TIME_COL_DAY = 'TD'         # 日期时间列（资产管理日）
    TIME_COL_MIN = 'TM'         # 分钟级时间列
    TIMESTAMP = 'T'             # 精确时间戳
    TWAP = 'TW'                 # 时间加权均价
    VWAP = 'VW'                 # 成交量加权均价
    SETTLEMENT_PRICE = 'SP'     # 结算价
    ADJUSTMENT_MUL = 'AM'       # 复权乘数
    ADJUSTMENT_ADD = 'AA'       # 复权加数
    UPPER_LIMIT_PRICE = 'ULP'   # 涨停价
    LOWER_LIMIT_PRICE = 'LLP'   # 跌停价
    PRE_SETTLEMENT_PRICE = 'PSP'# 前一交易日结算价
    OPEN_ADJUSTED = 'OA'        # 复权开盘价
    HIGH_ADJUSTED = 'HA'        # 复权最高价
    LOW_ADJUSTED = 'LA'         # 复权最低价
    CLOSE_ADJUSTED = 'CA'       # 复权收盘价
    ADJUST_SUFFIX = 'ADJ'       # 复权后缀标记
    PRODUCT_NAME = 'PN'         # 品种名称（用于多品种合并表中过滤）


@dataclass(frozen=True, slots=True)
class DataColumnRef:
    """One exact source-bound data column, including its series and policy.

    ``DataColumn`` remains the closed set of TradeResearch-native columns.
    This reference represents Bundle-owned additions and is intentionally
    qualified by installation and node so two columns named ``CA`` never
    collapse across sources.
    """

    column_key: str
    factor_name_token: str
    value_type: str
    authority: str
    bundle_id: str
    bundle_version: str
    bundle_fingerprint: str
    member_id: str
    installation_ref: str
    node_id: str
    product_ref: str
    series_ref: str | None = None
    source_column: str | None = None
    native_column: str | None = None
    adjustment: tuple[tuple[str, str | None], ...] = ()
    schema_version: int = 1

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("unsupported data column reference version")
        required = (
            "column_key", "factor_name_token", "value_type", "authority",
            "bundle_id", "bundle_version", "member_id", "installation_ref",
            "node_id", "product_ref",
        )
        for name in required:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"data column {name} must be a non-empty string")
        digest = (
            self.bundle_fingerprint.removeprefix("sha256:")
            if isinstance(self.bundle_fingerprint, str) else ""
        )
        if (len(digest) != 64
                or any(char not in "0123456789abcdefABCDEF" for char in digest)
                or not self.bundle_fingerprint.startswith("sha256:")):
            raise ValueError("data column bundle_fingerprint must be sha256")
        if self.series_ref is not None and (
            not isinstance(self.series_ref, str) or not self.series_ref.strip()
        ):
            raise ValueError("data column series_ref must be non-empty or None")
        for name in ("source_column", "native_column"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"data column {name} must be non-empty or None")
        if self.source_column is None and self.native_column is None:
            raise ValueError("data column requires source_column or native_column")
        adjustment = self.adjustment
        if adjustment is None:
            adjustment = ()
            object.__setattr__(self, "adjustment", adjustment)
        if isinstance(adjustment, Mapping):
            adjustment = tuple(sorted(
                (str(key), None if value is None else str(value))
                for key, value in adjustment.items()
            ))
            object.__setattr__(self, "adjustment", adjustment)
        if not isinstance(adjustment, tuple) or any(
            not isinstance(item, tuple) or len(item) != 2
            or not isinstance(item[0], str)
            or (item[1] is not None and not isinstance(item[1], str))
            for item in adjustment
        ):
            raise TypeError("data column adjustment must be a mapping or canonical tuple")
        if len({key for key, _value in adjustment}) != len(adjustment):
            raise ValueError("data column adjustment keys must be unique")
        canonical_adjustment = tuple(sorted(adjustment))
        if adjustment != canonical_adjustment:
            object.__setattr__(self, "adjustment", canonical_adjustment)

    @property
    def name(self) -> str:
        """Compatibility name used by legacy expression inspection code."""
        return self.native_column or self.source_column or self.column_key

    @property
    def value(self) -> str:
        """Factor-name token declared by the source, such as ``CA``."""
        return self.factor_name_token

    def manifest(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "column_key": self.column_key,
            "factor_name_token": self.factor_name_token,
            "value_type": self.value_type,
            "authority": self.authority,
            "bundle_id": self.bundle_id,
            "bundle_version": self.bundle_version,
            "bundle_fingerprint": self.bundle_fingerprint,
            "member_id": self.member_id,
            "installation_ref": self.installation_ref,
            "node_id": self.node_id,
            "product_ref": self.product_ref,
            "series_ref": self.series_ref,
            "source_column": self.source_column,
            "native_column": self.native_column,
            "adjustment": dict(self.adjustment),
        }

    @classmethod
    def from_value(cls, value: object) -> "DataColumnRef":
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ValueError("typed data column reference must be an object")
        allowed = {
            "schema_version", "column_key", "factor_name_token", "value_type",
            "authority", "bundle_id", "bundle_version", "bundle_fingerprint",
            "member_id", "installation_ref", "node_id", "product_ref",
            "series_ref", "source_column", "native_column", "adjustment",
        }
        if set(value) - allowed:
            raise ValueError("typed data column reference has unsupported fields")
        fields = dict(value)
        if "adjustment" in fields and isinstance(fields["adjustment"], Mapping):
            fields["adjustment"] = tuple(sorted(
                (str(key), None if item is None else str(item))
                for key, item in fields["adjustment"].items()
            ))
        try:
            return cls(**fields)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid typed data column reference: {exc}") from exc


def normalize_data_column(value: Any) -> DataColumn | DataColumnRef:
    """Read a legacy enum/string or a fully source-qualified column ref."""
    if isinstance(value, (DataColumn, DataColumnRef)):
        return value
    if isinstance(value, Mapping):
        return DataColumnRef.from_value(value)
    return DataColumn(value)

if __name__ == '__main__':
    DataColumn('OPEN')
    DataColumn('O')
    DataColumn('DataColumn.OPEN')
    DataColumn['OPEN']
    DataColumn['O']
    DataColumn['DataColumn.OPEN']
