from pathlib import Path
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sources.LocalCNFutures.nautilus_catalog import _selected_signal_rows


def test_legacy_large_row_group_reads_bounded_batches_and_preserves_ordinals(tmp_path):
    path = tmp_path / 'legacy.parquet'
    pq.write_table(pa.table({'trade_timestamp': np.arange(147390, dtype=np.int64), 'close': np.arange(147390)}), path, row_group_size=147390)
    reader = pq.ParquetFile(path)
    sizes = []
    class BoundedReader:
        metadata, schema_arrow = reader.metadata, reader.schema_arrow
        def iter_batches(self, **kwargs):
            for batch in reader.iter_batches(**kwargs):
                sizes.append(batch.num_rows)
                yield batch
        def read_row_group(self, *args, **kwargs):
            pytest.fail('legacy row groups must not be materialized as a full Arrow table')
    rows = list(_selected_signal_rows(BoundedReader(), path, columns=['trade_timestamp', 'close'], start_ms=2040, end_ms=2060))
    assert max(sizes) <= 2048 and len(sizes) > 1
    assert [index for index, _ in rows] == list(range(2041, 2062))
    assert [row['close'] for _, row in rows] == list(range(2040, 2061))


def test_duplicate_at_batch_boundary_fails_instead_of_silently_choosing_a_row(tmp_path):
    path = tmp_path / 'duplicates.parquet'
    times = list(range(2048)) + [2047, 2048]
    pq.write_table(pa.table({'trade_timestamp': times}), path)
    with pytest.raises(ValueError, match='not strictly increasing'):
        list(_selected_signal_rows(pq.ParquetFile(path), path, columns=['trade_timestamp'], start_ms=0, end_ms=3000))
