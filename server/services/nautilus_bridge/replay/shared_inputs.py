"""Catalog → shared immutable Arrow handles; no Python event construction."""
from concurrent.futures import CancelledError
from contextlib import closing
import os
from pathlib import Path
from time import monotonic

from traderesearch_data.shared_cache import host_input_cache


def _iter_handles(path):
    socket_path = os.environ.get("TR_DATA_IO_SOCKET_PATH")
    if socket_path:
        from server.data_io.client import DataIOClient
        yield from DataIOClient(socket_path).iter_parquet_handles(path)
        return
    # Local development fallback. Managed node containers set the socket path,
    # making the host data-I/O process the only cache producer for this path.
    yield from host_input_cache().iter_parquet_handles(path)


def catalog_input_handles(folder, receipt, event_type):
    """Read only receipt-listed publications in deterministic file order.

    Rust validates ts_init order and performs exact range filtering. Bundle raw
    schemas are not silently interpreted as Nautilus events here.
    """
    import pyarrow.parquet as pq
    root = Path(folder).resolve(strict=True)
    files = []
    for item in receipt['catalog_files']:
        path = (root / item['path']).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError('catalog input escapes frozen root')
        type_name = item.get('type_name')
        if type_name is None:
            # Older receipts did not retain the native Arrow type metadata.
            type_name = (pq.read_schema(path).metadata or {}).get(b'type_name',b'').decode()
        if type_name == event_type:
            files.append(path)
    if not files:
        raise ValueError(f'no frozen {event_type} catalog input')
    for path in sorted(files):
        yield from _iter_handles(path)


def replay_shared_catalogs(engine, rows, *, chunk_size, max_chunk_events,
                           max_input_events, start, end, query_memory_limit_bytes,
                           additional_catalogs=(), settlement_rows=(), check_cancelled=None,
                           instrument_catalogs=()):
    from nautilus_trader._libnautilus import replay_shared_inputs
    from nautilus_trader.model import NautilusDataType
    next_check = 0.0
    cancellation = None

    def checked_handles(handles):
        nonlocal next_check, cancellation
        with closing(handles):
            while True:
                now = monotonic()
                if now >= next_check:
                    next_check = now + 0.25
                    try:
                        check_cancelled()
                    except CancelledError as exc:
                        cancellation = exc
                        raise
                try:
                    yield next(handles)
                except StopIteration:
                    return

    def source(folder, receipt, event_type):
        handles = catalog_input_handles(folder, receipt, event_type)
        return checked_handles(handles) if check_cancelled is not None else handles

    sources = [(NautilusDataType.Instrument, source(item["root"], item["receipt"], "FuturesContract"))
               for item in instrument_catalogs]
    sources.extend((NautilusDataType.Bar, source(folder, receipt, "Bar"))
                   for folder, _catalog, receipt, _instrument in rows)
    sources.extend((NautilusDataType.InstrumentClose, source(folder, receipt, "InstrumentClose"))
        for folder, _catalog, receipt, _instrument in settlement_rows)
    sources.extend((
        getattr(NautilusDataType, item["type_name"])
        if item["type_name"] in {"InstrumentClose", "InstrumentStatus"}
        else NautilusDataType.Custom(str(item["type_name"])),
        source(item["root"], item["receipt"], item["type_name"]))
                   for item in additional_catalogs)
    try:
        memory_per_stream = query_memory_limit_bytes // len(sources)
        if memory_per_stream == 0:
            raise ValueError("query memory budget is smaller than the shared stream count")
        return replay_shared_inputs(engine, sources, chunk_size=chunk_size,
            max_chunk_events=max_chunk_events, max_input_events=max_input_events,
            max_input_batch_bytes=memory_per_stream,
            start=start, end=end)
    except Exception:
        # The PyO3 replay binding wraps input exceptions as RuntimeError.
        if cancellation is not None:
            raise cancellation from None
        raise
    finally:
        for _kind, handles in sources:
            handles.close()
