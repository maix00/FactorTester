"""
ProductDataView — 围绕 Product + DataFreq 的 DataFrame 视图层。

核心职责：
  - 懒加载 DataFrame（委托 DataHub → IdleResourceManager 按 (namespace, key) 缓存）
  - 列名映射（原始 Parquet 列名 → DataColumn 标准枚举）
  - 时间索引构建（将日期列 + 时间列组合为 MultiIndex）
  - 复权价格计算（OPEN_ADJUSTED / CLOSE_ADJUSTED 等）
  - 按 DataSource 过滤可用频率

使用方式：
  product.DAY1.load_data()                   # 自动缓存，5 分钟无访问后释放
  product.DAY1.get_data(start=..., end=...)  # 时间范围切片

缓存策略：
  - DataHub 统一管理，namespace='datameta'
  - 同一 parquet 文件被多个品种共享时只加载一次
  - 默认 300 秒 TTL，每次访问自动刷新时间戳

注意：本对象不保留 self.data 属性，所有数据通过 DataHub 存取。
"""
from __future__ import annotations

from typing import List, Dict, Optional, Tuple, Any, cast

import numpy as np
import pandas as pd

from tools.data.types import UniqueNameObject
from ..hub import DataHub
from ..types import DataIndex, finest_index, DataFreq, DataColumn
from ..providers.DataProviderProductTS import DataProviderProductTS as DataSource
from .projection import available_raw_columns, raw_columns_for, read_cache_key

# DataHub 中产品数据视图使用的 namespace 常量
_DATAMETA_NAMESPACE = "datameta"
# 默认空闲 TTL（秒）：5 分钟无访问后自动回收
_DEFAULT_IDLE_TTL = 300

class ProductDataView(UniqueNameObject):
    """
    产品数据视图。

    封装了一个 Product 在特定 DataFreq 下的 DataFrame 视图，并提供：
      - 懒加载 + IdleResourceManager 缓存（自动回收闲置数据）
      - 列名映射（原始文件列名 → DataColumn 标准名称）
      - 时间索引构建（将日期/时间列设为 MultiIndex）
  - 按 DataTime 运行窗口过滤
      - 复权价格计算

    一般不直接实例化，而是通过 Product.MIN1 / Product.DAY1 访问。
    """

    def __new__(cls, object: Any, alias: Optional[str] = None, *args, **kwargs):
        alias = alias if alias else ('(' + object.alias + ')' + ('_' + alias if alias else ''))
        return super().__new__(cls, alias=alias, **kwargs)

    def __init__(self, object: Any, data_freq: DataFreq, 
                 alias: Optional[str] = None, *args, **kwargs):
        if not hasattr(self, '_initialized'):
            alias = alias if alias else ('(' + object.alias + ')' + ('_' + alias if alias else ''))
            super().__init__(alias=alias)
            self.object = object                           # 关联的 Product
            self.freq = data_freq                          # 所属数据频率
            self.current_source: DataSource
            self.path: Any = None
            self.timezone = kwargs.get('timezone', None)  # 时区（用于时间列本地化）
            self._day_periods: Optional[int] = None       # 缓存：每日 bar 数

    # ── 兼容入口：旧代码仍可通过这里拿到当前选择的源 ──

    def list_available_sources(self) -> List[DataSource]:
        return DataSource.available_for_product(self.object, self.freq)
    
    def next_available_source(self) -> Optional[DataSource]:
        return DataSource.select_for_product(self.object, self.freq)

    def is_available(self) -> bool:
        return bool(self.next_available_source())
    
    def set_current_source(self, source: Any) -> DataSource:
        if self.object in source and source.freq == self.freq:
            self.current_source = source
            return source
        else:
            raise ValueError(f"Data source {source.key} is not available for object {self.object.name}")
        
    def get_current_source(self) -> DataSource:
        if not hasattr(self, 'current_source'):
            if not (source := self.next_available_source()):
                 raise ValueError(f"No data source available for object {self.object.name}")
            self.current_source = source
        return self.current_source

    # ── day_periods 缓存 ──

    @property
    def day_periods(self) -> int:
        """该产品+频率下每日的 bar 数量（懒计算，一次求值后缓存）。"""
        if self._day_periods is not None:
            return self._day_periods
        df = self.get_data()
        idx_level = finest_index(df.index)
        dates = pd.Series(getattr(pd.DatetimeIndex(idx_level), 'date'))
        day_boundaries = np.diff(np.where(dates != dates.shift(1))[0])
        if len(day_boundaries) == 0:
            self._day_periods = int(len(df))
        else:
            self._day_periods = int(pd.Series(day_boundaries).mode().iloc[0])
        return self._day_periods

    # ── 资源 ID ──

    def _resource_id(self) -> str:
        """生成 DataHub 的 resource key: '{source_alias}:{product_name}:{freq_name}'。"""
        source = self.get_current_source()
        return f"{source.key}:{self.object.name}:{self.freq.name}"

    # ── 数据加载（委托给 IdleResourceManager） ──

    def _load_raw_file(
        self,
        source: DataSource,
        *,
        raw_columns: Optional[Tuple[str, ...]] = None,
        filters: Optional[Tuple[Tuple[str, str, Any], ...]] = None,
    ) -> pd.DataFrame:
        """从磁盘读取原始文件（不解映射、不建索引）。"""
        self.path = source.get_path(self.object)
        if self.path.endswith('.csv'):
            return pd.read_csv(self.path, usecols=list(raw_columns) if raw_columns else None)
        elif self.path.endswith('.xlsx'):
            return pd.read_excel(self.path, usecols=list(raw_columns) if raw_columns else None)
        elif self.path.endswith('.parquet'):
            return pd.read_parquet(
                self.path,
                columns=list(raw_columns) if raw_columns else None,
                filters=list(filters) if filters else None,
            )
        else:
            raise ValueError("Unsupported file type")

    def _load_and_process(self, source: Optional[DataSource] = None,
                          data_cols_mapping: Optional[Dict[Any, Any]] = None,
                          time_cols_mapping: Optional[Dict[Any, Any]] = None,
                          time_index: Optional[Any] = None,
                          filter_object: bool = False,
                          filter_object_attr: str = 'name',
                          raw_columns: Optional[Tuple[str, ...]] = None,
                          raw_filters: Optional[Tuple[Tuple[str, str, Any], ...]] = None) -> pd.DataFrame:
        """
        完整的「加载 + 后处理」流程。
        不修改 self，返回处理好的 DataFrame（由 IdleResourceManager 缓存）。
        """
        src = self.set_current_source(source) if source is not None else self.get_current_source()
        df = self._load_raw_file(src, raw_columns=raw_columns, filters=raw_filters)
        if df.empty:
            return df

        # 时间列映射
        ds = self.get_current_source()
        if time_cols_mapping is not None:
            ds.set_time_cols_mapping(time_cols_mapping)
        df = df.reset_index(drop=True)
        df = df.rename(columns=ds.time_cols_mapping)

        # 数据列映射
        if data_cols_mapping is not None:
            ds.set_data_cols_mapping(data_cols_mapping)
        df = df.rename(columns=ds.data_cols_mapping)

        # 过滤 object
        if filter_object:
            filter_object_name = getattr(self.object, filter_object_attr)
            df = df[df[DataColumn.PRODUCT_NAME] == filter_object_name]

        # 构建时间索引
        if time_index is None:
            time_index = sorted(ds.time_cols_mapping.values(), key=lambda x: DataFreq(x).value, reverse=True)
        for col in time_index:
            if col not in df.columns:
                raise ValueError(f"Column {col} not found in data")
            df[col] = pd.to_datetime(df[col])
        df = df.set_index(time_index).sort_index()

        # 时区处理
        index = df.index
        index_tzaware_list = []
        for col in index.names:
            col = str(col)
            level_index = index.get_level_values(col)
            assert isinstance(level_index, pd.DatetimeIndex)
            if DataFreq(col).is_day_multiple():
                if level_index.tz is not None:
                    level_index = level_index.tz_localize(None)
            else:
                if level_index.tz is None:
                    level_index = level_index.tz_localize(self.timezone)
                elif level_index.tz is not None and str(level_index.tz) != self.timezone:
                    level_index = level_index.tz_convert(self.timezone)
            index_tzaware_list.append(level_index)
        df.index = pd.MultiIndex.from_arrays(index_tzaware_list, names=index.names)

        return df

    # ── 对外 API ──

    def load_data(self, source: Optional[Any] = None,
                  loaded_data: Optional[pd.DataFrame] = None,
                  data_cols_mapping: Optional[Dict[Any, Any]] = None,
                  time_cols_mapping: Optional[Dict[Any, Any]] = None,
                  time_index: Optional[Any] = None,
                  filter_object: bool = False,
                  filter_object_attr: str = 'name',
                  force_reload: bool = False, **kwargs) -> pd.DataFrame:
        """
        加载数据（委托给 IdleResourceManager 缓存）。

        若 loaded_data 不为 None，直接使用传入数据并处理后返回（不走缓存）。
        force_reload=True 时跳过缓存，重新从文件加载。
        """
        if loaded_data is not None:
            # 直接使用传入数据，不走缓存
            df = loaded_data
            if not df.empty:
                ds = self.set_current_source(source) if source is not None else self.get_current_source()
                if time_cols_mapping is not None:
                    ds.set_time_cols_mapping(time_cols_mapping)
                if data_cols_mapping is not None:
                    ds.set_data_cols_mapping(data_cols_mapping)
                if filter_object:
                    filter_object_name = getattr(self.object, filter_object_attr)
                    df = df[df[DataColumn.PRODUCT_NAME] == filter_object_name]
                if time_index is None:
                    time_index = sorted(ds.time_cols_mapping.values(), key=lambda x: DataFreq(x).value, reverse=True)
                for col in time_index:
                    if col not in df.columns:
                        raise ValueError(f"Column {col} not found in data")
            return cast(pd.DataFrame, df)

        # 通过 DataHub 缓存（传自定义 reader 保留实例上下文）
        hub = DataHub.get_instance()
        resource_key = self._resource_id_for_source(source)

        return hub.load(
            namespace=_DATAMETA_NAMESPACE,
            key=resource_key,
            ttl=_DEFAULT_IDLE_TTL,
            force_reload=force_reload,
            reader=lambda _: self._load_and_process(
                source=source,
                data_cols_mapping=data_cols_mapping,
                time_cols_mapping=time_cols_mapping,
                time_index=time_index,
                filter_object=filter_object,
                filter_object_attr=filter_object_attr,
            ),
        )

    def _resource_id_for_source(self, source: Optional[Any]) -> str:
        if source is None:
            return self._resource_id()
        return f"{source.key}:{self.object.name}:{self.freq.name}"

    def _load_projected_data(
        self,
        *,
        source: DataSource,
        canonical_columns: Tuple[str, ...],
        raw_filters: Tuple[Tuple[str, str, Any], ...] = (),
    ) -> pd.DataFrame:
        path = source.get_path(self.object)
        raw_columns = raw_columns_for(
            time_mapping=source.time_cols_mapping,
            data_mapping=source.data_cols_mapping,
            canonical_columns=canonical_columns,
            available_columns=available_raw_columns(path),
        )
        resource_key = read_cache_key(
            base_key=self._resource_id_for_source(source),
            path=path,
            raw_columns=raw_columns,
            filters=raw_filters,
        )
        return DataHub.get_instance().load(
            namespace=_DATAMETA_NAMESPACE,
            key=resource_key,
            ttl=_DEFAULT_IDLE_TTL,
            reader=lambda _: self._load_and_process(
                source=source,
                raw_columns=raw_columns,
                raw_filters=raw_filters,
            ),
        )

    def _projection_filters(
        self,
        *,
        source: DataSource,
        start_dt: Optional[Any],
        end_dt: Optional[Any],
        warmup_window: Optional[Any],
    ) -> Tuple[Tuple[str, str, Any], ...]:
        if start_dt is None and end_dt is None:
            return ()
        if not (
            start_dt is not None
            and end_dt is not None
            and getattr(start_dt, "is_set", False)
            and getattr(end_dt, "is_set", False)
        ):
            return self._projection_filters_from_processed_axis(
                source=source,
                start_dt=start_dt,
                end_dt=end_dt,
                warmup_window=warmup_window,
            )

        raw_time_columns = tuple(str(column) for column in source.time_cols_mapping)
        axis = self._load_raw_projection_axis(source=source, raw_columns=raw_time_columns)
        if len(axis.index) == 0:
            return ()

        precisions = {
            getattr(value, "precision", None)
            for value in (start_dt, end_dt)
            if value is not None and getattr(value, "is_set", False)
        }
        if "trading_day" in precisions:
            canonical_time = DataFreq.DAY1.name
        else:
            canonical_time = min(
                source.time_cols_mapping.values(),
                key=lambda value: DataFreq(value).value,
            )
        raw_time = next(
            raw
            for raw, canonical in source.time_cols_mapping.items()
            if canonical == canonical_time
        )
        values = pd.DatetimeIndex(axis[raw_time])
        start = self._source_naive_timestamp(start_dt.ts, source)
        end = self._source_naive_timestamp(end_dt.ts, source)
        if canonical_time == DataFreq.DAY1.name:
            start = start.normalize()
            end = end.normalize()
        mask = np.asarray((values >= start) & (values <= end), dtype=bool)
        positions = np.flatnonzero(mask)
        if len(positions) == 0:
            return ()
        left = int(positions[0])
        if warmup_window is not None:
            finest_raw = min(
                source.time_cols_mapping,
                key=lambda raw: DataFreq(source.time_cols_mapping[raw]).value,
            )
            event_index = pd.DatetimeIndex(axis[finest_raw])
            warmup_frame = pd.DataFrame(index=event_index)
            warmup_bars = self._warmup_window_to_bars(warmup_window, warmup_frame)
            left = max(0, left - warmup_bars)
        lower = values[left]
        upper = values[int(positions[-1])]
        return (
            (str(raw_time), ">=", lower),
            (str(raw_time), "<=", upper),
        )

    def _load_raw_projection_axis(
        self,
        *,
        source: DataSource,
        raw_columns: Tuple[str, ...],
    ) -> pd.DataFrame:
        path = source.get_path(self.object)
        resource_key = read_cache_key(
            base_key=f"{self._resource_id_for_source(source)}:axis",
            path=path,
            raw_columns=raw_columns,
            filters=(),
        )
        return DataHub.get_instance().load(
            namespace=_DATAMETA_NAMESPACE,
            key=resource_key,
            ttl=_DEFAULT_IDLE_TTL,
            reader=lambda _: self._load_raw_file(source, raw_columns=raw_columns),
        )

    def _projection_filters_from_processed_axis(
        self,
        *,
        source: DataSource,
        start_dt: Optional[Any],
        end_dt: Optional[Any],
        warmup_window: Optional[Any],
    ) -> Tuple[Tuple[str, str, Any], ...]:
        axis = self._load_projected_data(source=source, canonical_columns=())
        selected = self._filter_data_by_calc_window(
            axis,
            start=start_dt,
            end=end_dt,
            warmup_window=warmup_window,
        )
        if len(selected.index) == 0:
            return ()
        canonical_time = min(
            source.time_cols_mapping.values(),
            key=lambda value: DataFreq(value).value,
        )
        raw_time = next(
            raw
            for raw, canonical in source.time_cols_mapping.items()
            if canonical == canonical_time
        )
        values = pd.DatetimeIndex(selected.index.get_level_values(canonical_time))
        lower = self._source_naive_timestamp(values.min(), source)
        upper = self._source_naive_timestamp(values.max(), source)
        return (
            (str(raw_time), ">=", lower),
            (str(raw_time), "<=", upper),
        )

    @staticmethod
    def _source_naive_timestamp(value: Any, source: DataSource) -> pd.Timestamp:
        timestamp = pd.Timestamp(value)
        if timestamp.tzinfo is not None:
            timezone = getattr(source, "timezone", None)
            if timezone:
                timestamp = timestamp.tz_convert(timezone)
            timestamp = timestamp.tz_localize(None)
        return timestamp
    
    def get_data(
        self,
        copy: bool = False,
        start_dt: Optional[Any] = None,
        end_dt: Optional[Any] = None,
        warmup_window: Optional[Any] = None,
        **kwargs,
    ) -> pd.DataFrame:
        """
        获取 DataFrame（通过 DataHub 缓存 + 自动回收）。
        start_dt/end_dt: DataTime | None，为 None 时对应边界不截断。
        warmup_window: 时间窗口，仅在 start_dt 已设置时用于按真实 bar 向左扩展计算窗口。
        copy=True 时返回副本，避免外部修改影响缓存。
        """
        if 'data' in kwargs and kwargs['data'] is not None:
            data = kwargs['data']
        else:
            data = self.load_data(**kwargs)

        if start_dt is not None or end_dt is not None:
            data = self._filter_data_by_calc_window(
                data,
                start=start_dt,
                end=end_dt,
                warmup_window=warmup_window,
            )
        return data.copy() if copy else data
    
    def get_level_index(self, level: Any, **kwargs) -> pd.Index:
        return self._get_level_index(self.get_data(**kwargs), level)

    def _get_level_index(self, index: Any, level: Any) -> pd.Index:
        if not isinstance(index, pd.Index):
            index = index.index
        assert isinstance(index, pd.Index)
        if isinstance(level, list):
            level = [next((lvl for lvl in index.names if str(lvl).split('@')[-1] == DataFreq(lvl_freq).name), None) for lvl_freq in level]
            return pd.MultiIndex.from_arrays([index.get_level_values(lvl) for lvl in level], names=level)
        else:
            level = next((lvl for lvl in index.names if str(lvl).split('@')[-1] == DataFreq(level).name), None)
            return index.get_level_values(level)

    def _filter_data_by_calc_window(
        self,
        data: pd.DataFrame,
        *,
        start: Optional[Any] = None,
        end: Optional[Any] = None,
        warmup_window: Optional[Any] = None,
        copy: bool = False,
    ) -> pd.DataFrame:
        """按 DataTime 起止边界截断数据，并可按真实 bar 向左扩展 warm-up。"""
        if len(data.index) == 0:
            return data
        if start is None and end is None:
            return data.copy() if copy else data

        from ..types import DataTime

        if start is not None and not isinstance(start, DataTime):
            raise TypeError(f"_filter_data_by_calc_window: start must be DataTime, got {type(start)}")
        if end is not None and not isinstance(end, DataTime):
            raise TypeError(f"_filter_data_by_calc_window: end must be DataTime, got {type(end)}")

        start_set = start is not None and start.is_set
        end_set = end is not None and end.is_set
        if not start_set and not end_set:
            return data.copy() if copy else data

        di = DataIndex(data.index)
        if start_set and end_set:
            mask = di.slice_by_datatime(start, end)
        else:
            start_ts = start.ts if start is not None and start_set else None
            end_ts = end.ts if end is not None and end_set else None
            mask = di.slice_by(start_ts, end_ts)
        if start_set and warmup_window is not None:
            mask = self._expand_window_mask_for_warmup(data, mask, warmup_window)
        data = cast(pd.DataFrame, data[mask])
        return cast(pd.DataFrame, data.copy()) if copy else data

    def _expand_window_mask_for_warmup(
        self,
        data: pd.DataFrame,
        mask: Any,
        warmup_window: Any,
    ) -> np.ndarray:
        mask_array = np.asarray(mask, dtype=bool)
        if mask_array.size == 0 or not mask_array.any():
            return mask_array
        warmup_bars = self._warmup_window_to_bars(warmup_window, data)
        if warmup_bars <= 0:
            return mask_array
        positions = np.flatnonzero(mask_array)
        left = max(0, int(positions[0]) - warmup_bars)
        expanded = mask_array.copy()
        expanded[left:int(positions[0])] = True
        return expanded

    def _warmup_window_to_bars(self, warmup_window: Any, data: pd.DataFrame) -> int:
        from tools.factors.adapters.alpha.rolling.windows import _resolve_windows

        if self._day_periods is None:
            self._day_periods = self._infer_day_periods_from_index(data.index)
        common, periods, product_periods = _resolve_windows(warmup_window, self.freq, [self.object])
        if common:
            return max(0, int(periods))
        return max(0, int(product_periods.get(self.object, 0)))

    @staticmethod
    def _infer_day_periods_from_index(index: pd.Index) -> int:
        finest = finest_index(index)
        dt_index = pd.DatetimeIndex(finest)
        if len(dt_index) == 0:
            return 0
        dates = pd.Series([ts.date() for ts in dt_index])
        counts = dates.value_counts(sort=False)
        if counts.empty:
            return int(len(dt_index))
        return int(counts.mode().iloc[0])
    
    @staticmethod
    def _get_adjusted_col_name(col: str) -> str:
        return f"{col}_ADJUSTED"
    
    @staticmethod
    def _get_nonadjusted_col_name(col: str) -> str:
        return col.replace("_ADJUSTED", "")
    
    @staticmethod
    def _check_is_adjusted(col: str) -> bool:
        return col.endswith("_ADJUSTED")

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
        cols = list(dict.fromkeys(cols))

        from tools.products.Futures import Futures

        src = self.set_current_source(source) if source is not None else self.get_current_source()
        required_columns = [
            self._get_nonadjusted_col_name(col) if self._check_is_adjusted(col) else col
            for col in cols
        ]
        if isinstance(self.object, Futures) and any(self._check_is_adjusted(col) for col in cols):
            required_columns.extend([
                DataColumn.ADJUSTMENT_MUL.name,
                DataColumn.ADJUSTMENT_ADD.name,
            ])
        raw_filters = self._projection_filters(
            source=src,
            start_dt=start_dt,
            end_dt=end_dt,
            warmup_window=warmup_window,
        )
        df = self._load_projected_data(
            source=src,
            canonical_columns=tuple(dict.fromkeys(required_columns)),
            raw_filters=raw_filters,
        )
        if df.empty:
            return df.iloc[:, 0:0].copy() if copy else df.iloc[:, 0:0]

        has_adjustment = (
            isinstance(self.object, Futures)
            and DataColumn.ADJUSTMENT_MUL.name in df.columns
            and DataColumn.ADJUSTMENT_ADD.name in df.columns
        )
        selected: dict[str, pd.Series] = {}
        for col in cols:
            if col in df.columns:
                selected[col] = df[col]
                continue
            if not self._check_is_adjusted(col):
                continue
            raw_col = self._get_nonadjusted_col_name(col)
            if raw_col not in df.columns:
                continue
            if has_adjustment:
                selected[col] = (
                    df[raw_col] * df[DataColumn.ADJUSTMENT_MUL.name]
                    + df[DataColumn.ADJUSTMENT_ADD.name]
                )
            else:
                # 未提供复权参数时，保持既有的原始列回退语义。
                selected[col] = df[raw_col]

        result = pd.DataFrame(selected, index=df.index, copy=False)
        if start_dt is not None or end_dt is not None:
            result = self._filter_data_by_calc_window(
                result,
                start=start_dt,
                end=end_dt,
                warmup_window=warmup_window,
            )
        return result.copy() if copy else result
