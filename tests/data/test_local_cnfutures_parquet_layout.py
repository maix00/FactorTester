from __future__ import annotations

import pandas as pd
import pyarrow.parquet as parquet

from sources.LocalCNFutures.parquet_layout import (
    MINUTE_ROW_GROUP_SIZE,
    write_minute_parquet,
)


def test_minute_parquet_writer_creates_prunable_row_groups(tmp_path):
    rows = MINUTE_ROW_GROUP_SIZE * 2 + 1
    expected = pd.DataFrame(
        {
            "trade_time": pd.date_range("2024-01-02 09:01", periods=rows, freq="1min"),
            "close_price": range(rows),
        }
    )
    path = tmp_path / "minute.parquet"

    write_minute_parquet(expected, path)

    metadata = parquet.ParquetFile(path).metadata
    assert metadata.num_row_groups == 3
    assert all(
        metadata.row_group(index).num_rows <= MINUTE_ROW_GROUP_SIZE
        for index in range(metadata.num_row_groups)
    )
    pd.testing.assert_frame_equal(pd.read_parquet(path), expected)
    assert not (tmp_path / ".minute.parquet.tmp").exists()


def test_failed_roll_publish_keeps_the_previous_parquet(tmp_path, monkeypatch):
    import pytest

    from sources.LocalCNFutures.parquet_layout import write_source_parquet

    path = tmp_path / "roller_info.parquet"
    previous = pd.DataFrame({"CLOSE": [100.0]})
    write_source_parquet(previous, path)
    before = path.read_bytes()

    def interrupted(_frame, output, **_kwargs):
        output.write(b"partial parquet")
        assert path.read_bytes() == before
        raise OSError("interrupted publication")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", interrupted)
    with pytest.raises(OSError, match="interrupted publication"):
        write_source_parquet(pd.DataFrame({"CLOSE": [99.0]}), path)

    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
