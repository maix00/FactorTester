"""Read-only source-owned normalization of historical physical MIN1 identities.

Canonical bridge input remains strict. Legacy identity must be present in the
source rows and agree with the frozen contract and portable source filename.
"""
from __future__ import annotations
from datetime import date, datetime
from pathlib import Path

from .contract_files import EXCHANGE_SHORT_TO_ID, portable_contract_filename, product_code_from_contract_uid

BASE = {'trade_time','trade_timestamp','trading_day','instrument_id','open_price',
        'highest_price','lowest_price','close_price','volume','open_interest'}


def schema_layout(path: Path, *, contract_uid: str, columns) -> dict:
    path=Path(path)
    product_code_from_contract_uid(contract_uid)  # Source-owned UID validation.
    exchange,kind,symbol,month=contract_uid.split('|')
    if path.name!=portable_contract_filename(contract_uid) or kind!='F':
        raise ValueError('physical source filename differs from frozen Local contract')
    columns=set(columns)
    if BASE-columns:raise ValueError('physical source missing fields: '+str(sorted(BASE-columns)))
    if 'contract_uid' in columns:profile='canonical_contract_uid'
    elif 'unique_instrument_id' in columns:profile='legacy_unique_instrument_id'
    elif 'exchange_id' in columns:profile='legacy_exchange_and_instrument_id'
    else:raise ValueError('legacy physical source has no independently verifiable row identity')
    return {'profile':profile,'expected_contract_uid':contract_uid,'expected_instrument_id':symbol+month,
            'expected_exchange_id':exchange,'columns':sorted(columns),
            'identity_policy':'row identity + frozen UID + exact portable filename; no filename-only inference'}


def layout(path: Path, *, contract_uid: str) -> dict:
    import pyarrow.parquet as pq
    return schema_layout(path,contract_uid=contract_uid,columns=pq.ParquetFile(path).schema_arrow.names)

def _normalize(batch, info):
    import pyarrow as pa
    import pyarrow.compute as pc
    def equal(column, value):
        values=batch.column(batch.schema.get_field_index(column))
        if values.null_count or not pc.all(pc.equal(values,value)).as_py():
            raise ValueError('physical row '+column+' differs from frozen contract identity')
    equal('instrument_id',info['expected_instrument_id'])
    if 'exchange_id' in batch.schema.names:
        values=batch.column(batch.schema.get_field_index('exchange_id')).to_pylist()
        if any(EXCHANGE_SHORT_TO_ID.get(v,v)!=info['expected_exchange_id'] for v in values):
            raise ValueError('physical row exchange_id differs from frozen contract identity')
    if 'unique_instrument_id' in batch.schema.names:
        equal('unique_instrument_id',info['expected_contract_uid'])
    if 'contract_uid' in batch.schema.names:
        equal('contract_uid',info['expected_contract_uid'])
        return batch
    if info['profile']=='legacy_unique_instrument_id':
        uid=batch.column(batch.schema.get_field_index('unique_instrument_id'))
    else:
        # Both row exchange and full contract symbol have already been checked;
        # this is their documented source-owned UID encoding, not a new identity.
        uid=pa.repeat(pa.scalar(info['expected_contract_uid']),batch.num_rows)
    return batch.append_column('contract_uid',uid)


def iter_contract_minute_bars(path: Path, *, contract_uid: str, start_ns: int, end_ns: int, batch_size: int=2048):
    from server.services.nautilus_bridge.market_data import MarketBar, minute_clock, _decimal
    from traderesearch_data.shared_cache import host_input_cache
    if not 1<=batch_size<=2048:raise ValueError('physical source batch size must be 1..2048')
    path=Path(path);info=layout(path,contract_uid=contract_uid)
    # Validate the row identity for the canonical branch too; the general bridge
    # reader still requires contract_uid and is not given any legacy fallback.
    columns=BASE | ({'contract_uid','unique_instrument_id','exchange_id'} & set(info['columns']))
    previous=None;ordinal=0
    for raw in host_input_cache().iter_parquet_batches(path,batch_size=batch_size,columns=sorted(columns)):
        batch=_normalize(raw,info)
        for row in batch.to_pylist():
            ordinal+=1
            clock=minute_clock(row['trade_time'],int(row['trade_timestamp']),raw_unit='ms')
            if previous is not None and clock.interval_end_ns<=previous:
                raise ValueError('physical source clocks duplicated or out of order')
            previous=clock.interval_end_ns
            if clock.interval_end_ns>end_ns:return
            if clock.interval_end_ns<start_ns:continue
            day=row['trading_day']
            day=day.date() if isinstance(day,datetime) else day
            if not isinstance(day,date):raise ValueError('physical trading_day must have a declared date type')
            yield MarketBar(contract_uid=row['contract_uid'],instrument_code=row['instrument_id'],
                trading_day=day,clock=clock,
                open=_decimal(row['open_price'],'open_price'),high=_decimal(row['highest_price'],'highest_price'),
                low=_decimal(row['lowest_price'],'lowest_price'),close=_decimal(row['close_price'],'close_price'),
                volume=_decimal(row['volume'],'volume'),open_interest=_decimal(row['open_interest'],'open_interest',optional=True),
                source_path=str(path),row_number=ordinal)
