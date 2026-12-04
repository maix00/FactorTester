from datetime import datetime
import hashlib
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sources.LocalCNFutures.minute_compat import iter_contract_minute_bars,layout
from server.services.nautilus_bridge.market_data import iter_minute_bars

UID='CFFEX|F|T|2403'
TS=1704159060000000000

def write(path, **overrides):
    values={'trade_time':[datetime(2024,1,2,9,31)],'trade_timestamp':[TS//10**6],
        'trading_day':[datetime(2024,1,2)],'instrument_id':['T2403'],'exchange_id':['CFFEX'],
        'unique_instrument_id':[UID],'open_price':[100.],'highest_price':[101.],
        'lowest_price':[99.],'close_price':[100.],'volume':[10],'open_interest':[100]}
    values.update(overrides)
    pq.write_table(pa.table({k:v for k,v in values.items() if v is not None}),path)


def test_legacy_unique_identity_is_normalized_without_writes_or_loosening_canonical_reader(tmp_path):
    path=tmp_path/'CFFEX_F_T_2403.parquet';write(path)
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='contract_uid'):list(iter_minute_bars(path))
    rows=list(iter_contract_minute_bars(path,contract_uid=UID,start_ns=TS,end_ns=TS,batch_size=1))
    assert len(rows)==1 and rows[0].contract_uid==UID and rows[0].row_number==1
    assert layout(path,contract_uid=UID)['profile']=='legacy_unique_instrument_id'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==before
    assert list(tmp_path.iterdir())==[path]


@pytest.mark.parametrize('field,value',[('instrument_id',['TL2403']),('exchange_id',['SHFE']),('unique_instrument_id',['CFFEX|F|TL|2403']),('unique_instrument_id',[None]),('contract_uid',['CFFEX|F|T|2406'])])
def test_inconsistent_or_null_row_identity_never_inherits_filename_identity(tmp_path,field,value):
    path=tmp_path/'CFFEX_F_T_2403.parquet';write(path,**{field:value})
    with pytest.raises(ValueError,match='identity'):list(iter_contract_minute_bars(path,contract_uid=UID,start_ns=TS,end_ns=TS))


def test_pair_identity_profile_needs_both_fields_and_canonical_path(tmp_path):
    path=tmp_path/'CFFEX_F_T_2403.parquet';write(path,unique_instrument_id=None)
    assert next(iter_contract_minute_bars(path,contract_uid=UID,start_ns=TS,end_ns=TS)).contract_uid==UID
    write(path,unique_instrument_id=None,exchange_id=None)
    with pytest.raises(ValueError,match='verifiable'):list(iter_contract_minute_bars(path,contract_uid=UID,start_ns=TS,end_ns=TS))
    write(path)
    with pytest.raises(ValueError,match='filename'):layout(path,contract_uid='CFFEX|F|TL|2403')


def test_canonical_source_is_identical_to_strict_bridge_reader(tmp_path):
    path=tmp_path/'CFFEX_F_T_2403.parquet';write(path,contract_uid=[UID])
    assert list(iter_contract_minute_bars(path,contract_uid=UID,start_ns=TS,end_ns=TS))==list(iter_minute_bars(path,expected_contract_uid=UID,start_ns=TS,end_ns=TS))
