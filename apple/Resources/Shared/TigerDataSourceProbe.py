"""One bounded device-local Tiger request. No order or permission-grab API."""
from __future__ import annotations

import contextlib
import itertools
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

MAX_INPUT = 65536
MAX_PRODUCTS = 20000
MAX_CACHE_BYTES = 64 * 1024 * 1024
_SYMBOL = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
_SAFE_ERRORS = {
    'account_mode_mismatch', 'account_unavailable', 'unprotected_configuration',
    'catalog_budget_exceeded', 'ambiguous_provider_identifier', 'unsupported_catalog_scope',
    'invalid_provider_identifier', 'input_budget_exceeded', 'empty_catalog_uncertain',
    'product_not_in_snapshot', 'configuration_changed', 'quote_identity_mismatch',
}
_PROVIDER_ERROR_CODES = {
    1: 'provider_server_error',
    2: 'provider_network_timeout',
    4: 'provider_access_forbidden',
    4000: 'quote_permission_required',
}


def _safe_error_code(error):
    """Return a stable public category without exposing a signed SDK message."""
    if isinstance(error, ValueError) and str(error) in _SAFE_ERRORS:
        return str(error)
    value = getattr(error, 'code', None)
    if type(value) is int:
        code = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        code = int(value)
    else:
        code = None
    if code in _PROVIDER_ERROR_CODES:
        return _PROVIDER_ERROR_CODES[code]
    if 'permission denied' in str(error).lower():
        return 'quote_permission_required'
    return 'tiger_request_failed'


def _client(request):
    from tigeropen import tiger_open_config
    from tigeropen.quote.quote_client import QuoteClient
    # Tiger SDK's default getmac probe can stall while discovering the default
    # interface on macOS. Its own fallback preserves the expected device_id
    # format without making every local data-source request wait on that scan.
    tiger_open_config.get_mac_address = tiger_open_config.fallback_get_mac_address
    credential = request['credential']
    # Do not inherit another connection's credential selection.
    for key in list(os.environ):
        if key.startswith('TIGEROPEN_'):
            del os.environ[key]
    if credential.get('properties_path'):
        path = Path(credential['properties_path']).resolve(strict=True)
        stat = path.stat()
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077 or stat.st_size > MAX_INPUT:
            raise ValueError('unprotected_configuration')
        if hashlib.sha256(path.read_bytes()).hexdigest() != credential.get('properties_sha256'):
            raise ValueError('configuration_changed')
        config = tiger_open_config.TigerOpenClientConfig(props_path=str(path), enable_dynamic_domain=False)
    else:
        config = tiger_open_config.TigerOpenClientConfig(
            props_path='/nonexistent/traderesearch-config', enable_dynamic_domain=False)
        config.tiger_id = credential['tiger_id']
        config.private_key = credential['private_key']
        config.account = credential['account']
    if bool(config.is_paper) != (request['mode'] == 'paper'):
        raise ValueError('account_mode_mismatch')
    config.timeout = 8
    config.retry_max_tries = 1
    config.retry_max_time = 8
    return config, QuoteClient(config, is_grab_permission=False)


def _cache_path(request):
    path = Path(request['cache_path'])
    if not path.is_absolute() or path.name != 'catalog.sqlite':
        raise ValueError('invalid_catalog_path')
    return path


@contextlib.contextmanager
def _cache_budget(request, path):
    """Serialize derived-cache writes and reserve data+journal space globally."""
    import fcntl
    root = Path(request.get('cache_root') or path.parent).resolve()
    if not path.resolve().is_relative_to(root):
        raise ValueError('invalid_catalog_path')
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = root / '.budget.lock'
    with lock.open('a+b') as stream:
        lock.chmod(0o600)
        fcntl.flock(stream, fcntl.LOCK_EX)
        files = list(itertools.islice(root.rglob('catalog.sqlite'), 129))
        if len(files) > 128:
            raise ValueError('catalog_cache_scope_budget_exceeded')
        others = []
        for item in files:
            stat = item.stat()
            if item.is_symlink() or not item.resolve().is_relative_to(root) or stat.st_uid != os.getuid():
                raise ValueError('invalid_catalog_cache')
            if item.resolve() != path.resolve():
                with item.open('rb') as db:
                    if db.read(16) != b'SQLite format 3\x00':
                        raise ValueError('invalid_catalog_cache')
                others.append((stat.st_mtime_ns, stat.st_size, item))
        # Each DB <=8 MiB; reserve another8 MiB for SQLite's rollback journal.
        reserve = 16 * 1024 * 1024
        size = sum(row[1] for row in others)
        for _, count, item in sorted(others):
            if size + reserve <= MAX_CACHE_BYTES:
                break
            item.unlink()  # Only disposable, validated catalog files under our root.
            size -= count
        yield


def _page(request):
    path = _cache_path(request)
    if not path.is_file():
        return {'status': 'ok', 'products': [], 'total': 0, 'has_more': False, 'state': 'not_loaded'}
    page, limit = request.get('page', 1), request.get('limit', 50)
    if type(page) is not int or not 1 <= page <= 100000 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('invalid_page')
    query = str(request.get('query') or '')
    if len(query) > 128:
        raise ValueError('invalid_query')
    query = '%' + query.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
    with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True, timeout=2) as db:
        db.execute('PRAGMA query_only=ON')
        where = "identifier LIKE ? ESCAPE '!' OR name LIKE ? ESCAPE '!'"
        total = db.execute('SELECT count(*) FROM products WHERE ' + where, (query, query)).fetchone()[0]
        rows = db.execute('SELECT payload FROM products WHERE ' + where + ' ORDER BY product_ref LIMIT ? OFFSET ?',
                          (query, query, limit, (page - 1) * limit)).fetchall()
        meta = dict(db.execute('SELECT key,value FROM metadata'))
    os.utime(path, None)
    return {'status': 'ok', 'products': [json.loads(row[0]) for row in rows], 'total': total,
            'has_more': page * limit < total, 'state': 'cached', 'snapshot': meta.get('snapshot'),
            'checked_at': meta.get('checked_at')}


def _rows(value):
    if hasattr(value, '__len__') and len(value) > MAX_PRODUCTS:
        raise ValueError('catalog_budget_exceeded')
    if hasattr(value, 'to_dict'):
        value = value.to_dict(orient='records')
    if not isinstance(value, list) or len(value) > MAX_PRODUCTS:
        raise ValueError('catalog_budget_exceeded')
    return value


def _refresh(request, client):
    kind, market = request.get('kind', 'stock'), str(request.get('market') or 'HK').upper()
    if kind == 'stock' and market in {'HK', 'US', 'CN'}:
        symbols = _rows(client.get_symbols(market=market))
        if any(not isinstance(symbol, str) for symbol in symbols):
            raise ValueError('invalid_provider_catalog')
        rows = [{'symbol': symbol} for symbol in symbols]
    elif kind == 'future' and re.fullmatch(r'[A-Z0-9]{1,12}', market):
        rows = _rows(client.get_future_contracts(market))
    else:
        raise ValueError('unsupported_catalog_scope')
    products = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('invalid_provider_catalog')
        identifier = row.get('contract_code') if kind == 'future' else row.get('symbol')
        if not isinstance(identifier, str) or not _SYMBOL.fullmatch(identifier):
            raise ValueError('invalid_provider_identifier')
        ref = 'product:tiger:' + kind + ':' + market + ':' + identifier
        if ref in seen:
            raise ValueError('ambiguous_provider_identifier')
        seen.add(ref)
        products.append({'product_ref': ref, 'source_product_ref': identifier,
            'name': str(row.get('name') or identifier)[:256], 'market': market, 'kind': kind,
            'availability': 'not_probed'})
    products.sort(key=lambda item: item['product_ref'])
    snapshot = hashlib.sha256(json.dumps(products, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    path = _cache_path(request)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # One scoped snapshot is replaced transactionally. Failure preserves the
    # previous complete directory; absence of a quote is never a deletion.
    with _cache_budget(request, path), sqlite3.connect(path, timeout=2) as db:
        db.execute('PRAGMA journal_mode=DELETE')
        db.execute('PRAGMA cache_size=-1024')
        if db.execute('PRAGMA page_size').fetchone()[0] != 4096:
            raise ValueError('invalid_catalog_page_size')
        db.execute('PRAGMA max_page_count=2048')  # <=8 MiB per scoped snapshot
        db.execute('CREATE TABLE IF NOT EXISTS products(product_ref TEXT PRIMARY KEY, identifier TEXT,name TEXT,payload TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT)')
        old = db.execute("SELECT value FROM metadata WHERE key='snapshot'").fetchone()
        if old and not products and db.execute('SELECT count(*) FROM products').fetchone()[0]:
            raise ValueError('empty_catalog_uncertain')
        if old is None or old[0] != snapshot:
            db.execute('DELETE FROM products')
            db.executemany('INSERT INTO products VALUES(?,?,?,?)', [(x['product_ref'], x['source_product_ref'], x['name'], json.dumps(x)) for x in products])
        db.executemany('INSERT OR REPLACE INTO metadata VALUES(?,?)', [('snapshot', snapshot), ('checked_at', str(time.time()))])
    path.chmod(0o600)
    return {'status': 'ok', 'total': len(products), 'snapshot': snapshot,
            'availability': 'catalog_only', 'market': market, 'kind': kind}


def perform(request):
    operation = request.get('operation')
    if operation == 'catalog_page':
        return _page(request)  # No SDK import, credentials, or network.
    if operation not in {'probe', 'catalog_refresh', 'catalog_scopes', 'quote_probe'} or request.get('mode') not in {'paper', 'live'}:
        raise ValueError('unsupported_operation')
    config, client = _client(request)
    if operation == 'quote_probe':
        path = _cache_path(request)
        with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True, timeout=2) as db:
            row = db.execute('SELECT payload FROM products WHERE product_ref=?', (request['product_ref'],)).fetchone()
        if row is None:
            raise ValueError('product_not_in_snapshot')
        product = json.loads(row[0])
        identifier = product['source_product_ref']
        frame = client.get_future_brief([identifier]) if product['kind'] == 'future' else client.get_stock_briefs([identifier])
        rows = _rows(frame)
        identity_key = 'identifier' if product['kind'] == 'future' else 'symbol'
        if any(str(row.get(identity_key) or '') != identifier for row in rows):
            raise ValueError('quote_identity_mismatch')
        return {'status': 'ok', 'product_ref': product['product_ref'], 'quote_status': 'received' if rows else 'no_quote',
                'checked_at': time.time(), 'realtime_validated': False}
    if operation == 'catalog_scopes':
        rows = _rows(client.get_future_exchanges())
        codes = [str(x.get('code') or '') for x in rows]
        if len(codes) > 128 or any(not re.fullmatch(r'[A-Z0-9]{1,12}', x) for x in codes):
            raise ValueError('invalid_provider_catalog')
        return {'status': 'ok', 'exchanges': sorted(set(codes))}
    if operation == 'catalog_refresh':
        return _refresh(request, client)
    from tigeropen.trade.trade_client import TradeClient
    assets = TradeClient(config).get_assets(account=config.account)
    if not assets:
        raise ValueError('account_unavailable')
    permissions = client.get_quote_permission() or []
    names = sorted({str(x.get('name') or '') for x in permissions if isinstance(x, dict)})
    if len(names) > 128:
        raise ValueError('permission_budget_exceeded')
    return {'status': 'ok', 'connection': 'reachable', 'mode': request['mode'],
            'quote_permissions': names, 'account_mask': '…' + str(config.account)[-4:],
            'checked_at': time.time(), 'order_entry_enabled': False}


def main():
    logging.disable(logging.CRITICAL)
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError('input_budget_exceeded')
        request = json.loads(raw)
        with open(os.devnull, 'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            result = perform(request)
    except Exception as error:
        result = {'status': 'error', 'code': _safe_error_code(error)}
    value = json.dumps(result, allow_nan=False)
    if len(value.encode()) > MAX_INPUT:
        value = '{"status":"error","code":"output_budget_exceeded"}'
    sys.stdout.write(value)


if __name__ == '__main__':
    main()
